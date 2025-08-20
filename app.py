
# app.py
# Streamlit CRM WhatsApp App
# Features:
# - Dashboard, WhatsApp Hub, Import/Export, Contacts
# - Rolling screen of contacts (auto-rotating highlight)
# - SQLite "inside spreadsheet" for contacts + tags
# - WhatsApp message builder with {placeholders} and bulk link generation
# - Simple survey (Google Form–like) that writes responses back into the DB
# - CSV import/export

import sqlite3
import pandas as pd
import streamlit as st
from datetime import datetime
import re
import time

DB_PATH = "crm_whatsapp.db"

# ----------------------------- Utilities -----------------------------

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    # Contacts
    cur.execute('''CREATE TABLE IF NOT EXISTS contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        first_name TEXT,
        last_name TEXT,
        phone TEXT UNIQUE,
        email TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );''')
    # Tags
    cur.execute('''CREATE TABLE IF NOT EXISTS tags (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE
    );''')
    # Contact-Tags
    cur.execute('''CREATE TABLE IF NOT EXISTS contact_tags (
        contact_id INTEGER,
        tag_id INTEGER,
        PRIMARY KEY (contact_id, tag_id),
        FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE,
        FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
    );''')
    # Messages
    cur.execute('''CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        body TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );''')
    # Surveys (simple config JSON)
    cur.execute('''CREATE TABLE IF NOT EXISTS surveys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE,
        config_json TEXT
    );''')
    # Survey responses
    cur.execute('''CREATE TABLE IF NOT EXISTS survey_responses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        survey_id INTEGER,
        submitted_at TEXT DEFAULT CURRENT_TIMESTAMP,
        phone TEXT,
        answers_json TEXT,
        FOREIGN KEY (survey_id) REFERENCES surveys(id) ON DELETE CASCADE
    );''')
    conn.commit()
    conn.close()

def fetch_df(query, params=()):
    conn = get_conn()
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()
    return df

def execute(query, params=(), many=False):
    conn = get_conn()
    cur = conn.cursor()
    if many:
        cur.executemany(query, params)
    else:
        cur.execute(query, params)
    conn.commit()
    conn.close()

def upsert_tag(tag_name):
    tag_name = tag_name.strip()
    if not tag_name:
        return None
    try:
        execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (tag_name,))
        df = fetch_df("SELECT id FROM tags WHERE name = ?", (tag_name,))
        return int(df.iloc[0]['id'])
    except Exception:
        return None

def link_contact_tags(contact_id, tag_names):
    # Clear existing
    execute("DELETE FROM contact_tags WHERE contact_id = ?", (contact_id,))
    for t in tag_names:
        tid = upsert_tag(t)
        if tid:
            execute("INSERT OR IGNORE INTO contact_tags(contact_id, tag_id) VALUES(?,?)", (contact_id, tid))

def get_contact_tags(contact_id):
    q = """
    SELECT t.name FROM tags t
    JOIN contact_tags ct ON ct.tag_id = t.id
    WHERE ct.contact_id = ?
    ORDER BY t.name
"""
    df = fetch_df(q, (contact_id,))
    return df['name'].tolist()

def phone_to_wa_link(phone, message):
    # Normalize phone: keep digits and '+'
    digits = re.sub(r"[^\d+]", "", str(phone or ""))
    # WhatsApp deep link
    import urllib.parse
    return f"https://wa.me/{digits}?text={urllib.parse.quote(message)}" if digits else ""

def substitute_placeholders(text, contact_row, tag_list):
    # Supported placeholders: {first}, {last}, {name}, {phone}, {email}, {tags}, {date}
    first = contact_row.get('first_name','') or ''
    last = contact_row.get('last_name','') or ''
    name = (first + " " + last).strip() or first or last
    phone = contact_row.get('phone','') or ''
    email = contact_row.get('email','') or ''
    tags = ", ".join(tag_list or [])
    today = datetime.now().strftime("%Y-%m-%d")
    return (text
            .replace("{first}", first)
            .replace("{last}", last)
            .replace("{name}", name)
            .replace("{phone}", phone)
            .replace("{email}", email)
            .replace("{tags}", tags)
            .replace("{date}", today)
            )

# ----------------------------- App Layout -----------------------------

st.set_page_config(page_title="CRM WhatsApp App", layout="wide")

init_db()

PAGES = ["Dashboard", "WhatsApp Hub", "Import / Export", "Contacts"]
page = st.sidebar.radio("Menu", PAGES)

st.sidebar.markdown("**Tips:**")
st.sidebar.write("- Use tags to target groups.\n- Save message templates with placeholders like {first} and {tags}.")
st.sidebar.write("- Share the survey link for members to fill.")

# Quick Stat functions
def kpi_cards():
    c1, c2, c3, c4 = st.columns(4)
    total_contacts = fetch_df("SELECT COUNT(*) as n FROM contacts")['n'].iloc[0]
    total_tags = fetch_df("SELECT COUNT(*) as n FROM tags")['n'].iloc[0]
    total_msgs = fetch_df("SELECT COUNT(*) as n FROM messages")['n'].iloc[0]
    total_responses = fetch_df("SELECT COUNT(*) as n FROM survey_responses")['n'].iloc[0]
    c1.metric("Contacts", total_contacts)
    c2.metric("Tags", total_tags)
    c3.metric("Message Templates", total_msgs)
    c4.metric("Survey Responses", total_responses)

# ----------------------------- Dashboard -----------------------------
if page == "Dashboard":
    st.title("📊 Dashboard")
    kpi_cards()

    st.subheader("Rolling Contacts")
    dfc = fetch_df("SELECT id, first_name, last_name, phone, email, created_at FROM contacts ORDER BY created_at DESC")
    if not dfc.empty:
        # Auto-rotate using a short pause to show the entry before refresh
        idx = st.session_state.get("roll_idx", 0) % len(dfc)
        st.write(f"Showing {idx+1} of {len(dfc)}")
        row = dfc.iloc[idx]
        st.info(f"**{row['first_name']} {row['last_name']}**  |  {row['phone']}  |  {row['email']}  |  Joined: {row['created_at']}")
        # advance index and sleep briefly so user can see it
        st.session_state["roll_idx"] = idx + 1
        time.sleep(1.2)
        st.experimental_rerun()
    else:
        st.warning("No contacts yet. Add some in the Contacts page or import from CSV.")

    st.divider()
    st.subheader("Tag Distribution")
    q = """
    SELECT t.name as tag, COUNT(*) as count
    FROM contact_tags ct
    JOIN tags t ON t.id = ct.tag_id
    GROUP BY t.name
    ORDER BY count DESC, t.name
"""
    tagdf = fetch_df(q)
    if not tagdf.empty:
        st.bar_chart(tagdf.set_index('tag'))
    else:
        st.write("No tags yet.")

    st.divider()
    st.subheader("Quick Survey Setup")
    with st.expander("Create a simple survey (title + questions)"):
        name = st.text_input("Survey Name", value="Lead Intake")
        qjson = st.text_area("Questions (one per line; add ' (select: a|b|c)' for options, or ' (rating: 1-5)')",
                             value="Full Name\nPhone\nInterest Area (select: Product|Business|Both)\nHow soon to start? (select: Today|This week|Later)\nCommitment level (rating: 1-5)")
        if st.button("Save / Update Survey"):
            questions = []
            for line in [x.strip() for x in qjson.splitlines() if x.strip()]:
                if "(select:" in line:
                    label, opts = line.split("(select:", 1)
                    options = [o.strip() for o in opts.rstrip(")").split("|")]
                    questions.append({"type":"select", "label":label.strip(), "options":options})
                elif "(rating:" in line:
                    label, rng = line.split("(rating:",1)
                    rng = rng.rstrip(")").strip()
                    start, end = [int(x) for x in rng.split("-")]
                    questions.append({"type":"rating", "label":label.strip(), "min":start, "max":end})
                else:
                    questions.append({"type":"text", "label":line})
            import json
            config = {"name": name, "questions": questions}
            execute("INSERT OR REPLACE INTO surveys(id, name, config_json) VALUES((SELECT id FROM surveys WHERE name=?), ?, ?)", (name, name, json.dumps(config)))
            st.success("Survey saved. Open WhatsApp Hub to share the link.")

# ----------------------------- WhatsApp Hub -----------------------------
elif page == "WhatsApp Hub":
    st.title("💬 WhatsApp Hub")
    kpi_cards()

    tab1, tab2, tab3 = st.tabs(["Message Templates", "Target & Send", "Survey"])

    with tab1:
        st.subheader("Create / Save a Message Template")
        title = st.text_input("Template Title", value="Welcome Message")
        body = st.text_area("Message Body (use placeholders: {first}, {last}, {name}, {phone}, {email}, {tags}, {date})",
                            value="Leader {first}, welcome to APLGO! Today is {date}. Your tag(s): {tags}. Let's win!")
        if st.button("Save Template"):
            execute("INSERT INTO messages(title, body) VALUES(?,?)", (title, body))
            st.success("Template saved.")
        st.write("Saved Templates")
        tmpl_df = fetch_df("SELECT id, title, body, created_at FROM messages ORDER BY created_at DESC")
        st.dataframe(tmpl_df, use_container_width=True, height=300)

    with tab2:
        st.subheader("Choose Target Group")
        # Filters by tag
        tags_df = fetch_df("SELECT name FROM tags ORDER BY name")
        selected_tags = st.multiselect("Send to contacts with ALL of these tags", tags_df['name'].tolist())
        # Load contacts meeting criteria
        if selected_tags:
            placeholders = ",".join(["?"]*len(selected_tags))
            q = f'''
            SELECT c.* FROM contacts c
            JOIN contact_tags ct ON ct.contact_id = c.id
            JOIN tags t ON t.id = ct.tag_id
            WHERE t.name IN ({placeholders})
            GROUP BY c.id
            HAVING COUNT(DISTINCT t.name) = {len(selected_tags)}
            ORDER BY c.created_at DESC
            '''
            targets = fetch_df(q, tuple(selected_tags))
        else:
            targets = fetch_df("SELECT * FROM contacts ORDER BY created_at DESC")
        st.write(f"Target contacts: {len(targets)}")

        # Pick a template or custom message
        tmpl_df = fetch_df("SELECT id, title, body FROM messages ORDER BY created_at DESC")
        tmpl_titles = ["(Custom)"] + tmpl_df['title'].tolist()
        pick = st.selectbox("Template", tmpl_titles)
        if pick != "(Custom)":
            body_text = tmpl_df.loc[tmpl_df['title']==pick, 'body'].iloc[0]
        else:
            body_text = ""
        message = st.text_area("Message", value=body_text, height=150)

        # Generate links table
        if st.button("Generate WhatsApp Links"):
            rows = []
            for _, r in targets.iterrows():
                cid = int(r['id'])
                tag_list = get_contact_tags(cid)
                msg = substitute_placeholders(message, r.to_dict(), tag_list)
                link = phone_to_wa_link(r['phone'], msg)
                rows.append({
                    "first_name": r['first_name'], "last_name": r['last_name'],
                    "phone": r['phone'], "email": r['email'],
                    "tags": ", ".join(tag_list),
                    "message": msg, "wa_link": link
                })
            out_df = pd.DataFrame(rows)
            st.success("Links generated. Click each link to open WhatsApp for that contact.")
            st.dataframe(out_df[["first_name","last_name","phone","tags","message","wa_link"]], use_container_width=True, height=400)

            csv = out_df.to_csv(index=False).encode("utf-8")
            st.download_button("Download Links CSV", data=csv, file_name="wa_links.csv", mime="text/csv")

    with tab3:
        st.subheader("Survey (Google Form–like)")
        # Pick survey
        s_df = fetch_df("SELECT id, name, config_json FROM surveys ORDER BY name")
        if s_df.empty:
            st.info("Create a survey on the Dashboard first.")
        else:
            names = s_df['name'].tolist()
            sname = st.selectbox("Survey", names)
            srow = s_df[s_df['name']==sname].iloc[0]
            import json
            config = json.loads(srow['config_json'])
            st.write(f"**Shareable path:** Open this app and go to *WhatsApp Hub → Survey* with `{sname}` selected to fill. Ask members to include their phone.")
            st.markdown("---")

            st.write("**Fill the Survey (for members):**")
            answers = {}
            phone = st.text_input("Your Phone (include country code, e.g., 2776...)", max_chars=20)
            for q in config['questions']:
                if q['type']=="text":
                    answers[q['label']] = st.text_input(q['label'])
                elif q['type']=="select":
                    answers[q['label']] = st.selectbox(q['label'], q['options'])
                elif q['type']=="rating":
                    answers[q['label']] = st.slider(q['label'], q['min'], q['max'], value=q['min'])

            if st.button("Submit Survey"):
                execute("INSERT INTO survey_responses(survey_id, phone, answers_json) VALUES(?,?,?)",
                        (int(srow['id']), phone, json.dumps(answers)))
                st.success("Thank you! Response submitted.")
                # Auto-tag contact if phone exists
                cdf = fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,))
                if not cdf.empty:
                    # Tag by survey name
                    link_contact_tags(int(cdf.iloc[0]['id']), get_contact_tags(int(cdf.iloc[0]['id'])) + [sname])

            st.markdown("---")
            st.write("**Survey Responses**")
            rdf = fetch_df("SELECT submitted_at, phone, answers_json FROM survey_responses WHERE survey_id = ? ORDER BY submitted_at DESC", (int(srow['id']),))
            if not rdf.empty:
                # Flatten answers
                expanded = []
                for _, rr in rdf.iterrows():
                    ans = json.loads(rr['answers_json'])
                    row = {"submitted_at": rr['submitted_at'], "phone": rr['phone']}
                    row.update(ans)
                    expanded.append(row)
                st.dataframe(pd.DataFrame(expanded), use_container_width=True, height=300)
            else:
                st.write("No responses yet.")

# ----------------------------- Import / Export -----------------------------
elif page == "Import / Export":
    st.title("📥 Import / Export")
    kpi_cards()

    st.subheader("Import Contacts from CSV")
    st.caption("Expected columns: first_name,last_name,phone,email,tags (optional, pipe-separated e.g., 'Prospect|NRM Buyers')")
    upl = st.file_uploader("Upload CSV", type=["csv"])
    if upl is not None:
        df = pd.read_csv(upl).fillna("")
        st.dataframe(df.head(), use_container_width=True)
        if st.button("Import Now"):
            # Insert/Update contacts
            for _, r in df.iterrows():
                # Upsert contact
                execute("""
                    INSERT INTO contacts(first_name,last_name,phone,email)
                    VALUES(?,?,?,?)
                    ON CONFLICT(phone) DO UPDATE SET
                        first_name=excluded.first_name,
                        last_name=excluded.last_name,
                        email=excluded.email
                """, (r.get('first_name',''), r.get('last_name',''), str(r.get('phone','')), r.get('email','')))
                # Link tags
                cdf = fetch_df("SELECT id FROM contacts WHERE phone = ?", (str(r.get('phone','')),))
                if not cdf.empty:
                    cid = int(cdf.iloc[0]['id'])
                    tags = [t.strip() for t in str(r.get('tags','')).split("|") if t.strip()]
                    if tags:
                        link_contact_tags(cid, tags)
            st.success("Import complete.")

    st.divider()
    st.subheader("Export Contacts to CSV")
    edf = fetch_df("""
    SELECT c.first_name, c.last_name, c.phone, c.email,
           GROUP_CONCAT(t.name, '|') as tags
    FROM contacts c
    LEFT JOIN contact_tags ct ON ct.contact_id = c.id
    LEFT JOIN tags t ON t.id = ct.tag_id
    GROUP BY c.id
    ORDER BY c.created_at DESC
    """)
    if not edf.empty:
        st.dataframe(edf, use_container_width=True, height=300)
        csv = edf.to_csv(index=False).encode("utf-8")
        st.download_button("Download Contacts CSV", data=csv, file_name="contacts_export.csv", mime="text/csv")
    else:
        st.info("No contacts available yet.")

# ----------------------------- Contacts -----------------------------
elif page == "Contacts":
    st.title("👥 Contacts")
    kpi_cards()

    st.subheader("Add / Edit Contact")
    # Simple form
    with st.form("contact_form", clear_on_submit=True):
        first = st.text_input("First Name")
        last = st.text_input("Last Name")
        phone = st.text_input("Mobile (country code, e.g., 2776...)")
        email = st.text_input("Email")
        tags_input = st.text_input("Tags (pipe-separated, e.g., Prospect|KZN|NRM Buyers)")
        submitted = st.form_submit_button("Save Contact")
        if submitted:
            if not phone:
                st.error("Phone is required (unique).")
            else:
                execute("""
                    INSERT INTO contacts(first_name,last_name,phone,email)
                    VALUES(?,?,?,?)
                    ON CONFLICT(phone) DO UPDATE SET
                        first_name=excluded.first_name,
                        last_name=excluded.last_name,
                        email=excluded.email
                """, (first, last, phone, email))
                # link tags
                cdf = fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,))
                if not cdf.empty:
                    cid = int(cdf.iloc[0]['id'])
                    tags = [t.strip() for t in tags_input.split("|") if t.strip()]
                    if tags:
                        link_contact_tags(cid, tags)
                st.success("Saved.")

    st.subheader("All Contacts")
    df = fetch_df("SELECT id, first_name, last_name, phone, email, created_at FROM contacts ORDER BY created_at DESC")
    if not df.empty:
        # Show tags per contact
        df['tags'] = df['id'].apply(lambda x: ", ".join(get_contact_tags(int(x))))
        st.dataframe(df[["first_name","last_name","phone","email","tags","created_at"]], use_container_width=True, height=400)

        # Quick delete
        st.write("Delete a contact (by phone):")
        del_phone = st.text_input("Phone to delete", key="del_phone")
        if st.button("Delete"):
            execute("DELETE FROM contacts WHERE phone = ?", (del_phone,))
            st.success("Deleted if existed.")
            st.experimental_rerun()
    else:
        st.info("No contacts yet.")
