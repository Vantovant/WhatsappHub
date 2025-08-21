# app.py
# Streamlit CRM WhatsApp App (Vanto) — clean indent, no rolling, search, clickable WA links

import sqlite3
import pandas as pd
import streamlit as st
from datetime import datetime
import re
import json

DB_PATH = "crm_whatsapp.db"

# ============================== DB & Utils ==============================

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT,
            last_name TEXT,
            phone TEXT UNIQUE,
            email TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS contact_tags (
            contact_id INTEGER,
            tag_id INTEGER,
            PRIMARY KEY (contact_id, tag_id),
            FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE,
            FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            body TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS surveys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE,
            config_json TEXT
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS survey_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            survey_id INTEGER,
            submitted_at TEXT DEFAULT CURRENT_TIMESTAMP,
            phone TEXT,
            answers_json TEXT,
            FOREIGN KEY (survey_id) REFERENCES surveys(id) ON DELETE CASCADE
        );
    """)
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
    tag_name = (str(tag_name or "")).strip()
    if not tag_name:
        return None
    execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (tag_name,))
    df = fetch_df("SELECT id FROM tags WHERE name = ?", (tag_name,))
    return int(df.iloc[0]["id"]) if not df.empty else None

def link_contact_tags(contact_id, tag_names):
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
    return df["name"].tolist()

def phone_to_wa_link(phone, message):
    digits = re.sub(r"[^\d+]", "", str(phone or ""))
    import urllib.parse
    return f"https://wa.me/{digits}?text={urllib.parse.quote(message)}" if digits else ""

def substitute_placeholders(text, contact_row, tag_list):
    first = contact_row.get("first_name", "") or ""
    last = contact_row.get("last_name", "") or ""
    name = (first + " " + last).strip() or first or last
    phone = contact_row.get("phone", "") or ""
    email = contact_row.get("email", "") or ""
    tags = ", ".join(tag_list or [])
    today = datetime.now().strftime("%Y-%m-%d")
    return (
        text.replace("{first}", first)
        .replace("{last}", last)
        .replace("{name}", name)
        .replace("{phone}", phone)
        .replace("{email}", email)
        .replace("{tags}", tags)
        .replace("{date}", today)
    )

def split_full_name(full):
    full = (full or "").strip()
    if not full:
        return "", ""
    if " " in full:
        f, l = full.split(" ", 1)
        return f.strip(), l.strip()
    return full, ""

def normalize_tags(raw):
    raw = (raw or "").strip()
    if not raw:
        return []
    # Accept "a|b|c" or "a, b, c"
    if "|" in raw:
        parts = [p.strip() for p in raw.split("|")]
    elif "," in raw:
        parts = [p.strip() for p in raw.split(",")]
    else:
        parts = [raw]
    return [p for p in parts if p]

# ============================== App Shell ==============================

st.set_page_config(page_title="CRM WhatsApp App", layout="wide")
init_db()

PAGES = ["Dashboard", "WhatsApp Hub", "Import / Export", "Contacts"]
page = st.sidebar.radio("Menu", PAGES)

st.sidebar.markdown("**Tips:**")
st.sidebar.write("- Use tags to target groups.\n- Templates support: {first} {last} {name} {phone} {email} {tags} {date}.\n- Import CSV/XLSX on the Import/Export page.")

def kpi_cards():
    c1, c2, c3, c4 = st.columns(4)
    total_contacts = fetch_df("SELECT COUNT(*) as n FROM contacts")["n"].iloc[0]
    total_tags = fetch_df("SELECT COUNT(*) as n FROM tags")["n"].iloc[0]
    total_msgs = fetch_df("SELECT COUNT(*) as n FROM messages")["n"].iloc[0]
    total_responses = fetch_df("SELECT COUNT(*) as n FROM survey_responses")["n"].iloc[0]
    c1.metric("Contacts", total_contacts)
    c2.metric("Tags", total_tags)
    c3.metric("Message Templates", total_msgs)
    c4.metric("Survey Responses", total_responses)

# ============================== Dashboard ==============================

if page == "Dashboard":
    st.title("📊 Dashboard")
    kpi_cards()

    st.subheader("Recent Contacts")
    dfc = fetch_df("""
        SELECT id, first_name, last_name, phone, email, created_at
        FROM contacts
        ORDER BY datetime(created_at) DESC
        LIMIT 20
    """)
    if not dfc.empty:
        dfc["name"] = (dfc["first_name"].fillna("") + " " + dfc["last_name"].fillna("")).str.strip()
        dfc["tags"] = dfc["id"].apply(lambda x: ", ".join(get_contact_tags(int(x))))
        st.dataframe(dfc[["name", "phone", "email", "tags", "created_at"]], use_container_width=True, height=380)
    else:
        st.info("No contacts yet. Import on **Import / Export** or add on **Contacts**.")

    st.divider()
    st.subheader("Tag Distribution")
    tagdf = fetch_df("""
        SELECT t.name as tag, COUNT(*) as count
        FROM contact_tags ct
        JOIN tags t ON t.id = ct.tag_id
        GROUP BY t.name
        ORDER BY count DESC, t.name
    """)
    if not tagdf.empty:
        st.bar_chart(tagdf.set_index("tag"))
    else:
        st.write("No tags yet.")

    st.divider()
    st.subheader("Quick Survey Setup")
    with st.expander("Create a simple survey (title + questions)"):
        name = st.text_input("Survey Name", value="Lead Intake")
        qtext = st.text_area(
            "Questions (one per line; add ' (select: a|b|c)' or ' (rating: 1-5)')",
            value="Full Name\nPhone\nInterest Area (select: Product|Business|Both)\nHow soon to start? (select: Today|This week|Later)\nCommitment level (rating: 1-5)"
        )
        if st.button("Save / Update Survey"):
            questions = []
            for line in [x.strip() for x in qtext.splitlines() if x.strip()]:
                if "(select:" in line:
                    label, opts = line.split("(select:", 1)
                    options = [o.strip() for o in opts.rstrip(")").split("|")]
                    questions.append({"type": "select", "label": label.strip(), "options": options})
                elif "(rating:" in line:
                    label, rng = line.split("(rating:", 1)
                    rng = rng.rstrip(")").strip()
                    start, end = [int(x) for x in rng.split("-")]
                    questions.append({"type": "rating", "label": label.strip(), "min": start, "max": end})
                else:
                    questions.append({"type": "text", "label": line})
            config = {"name": name, "questions": questions}
            execute(
                "INSERT OR REPLACE INTO surveys(id, name, config_json) VALUES((SELECT id FROM surveys WHERE name=?), ?, ?)",
                (name, name, json.dumps(config))
            )
            st.success("Survey saved. Use WhatsApp Hub → Survey to collect responses.")

# ============================== WhatsApp Hub ==============================

elif page == "WhatsApp Hub":
    st.title("💬 WhatsApp Hub")
    kpi_cards()

    tab1, tab2, tab3 = st.tabs(["Message Templates", "Target & Send", "Survey"])

    # ---------- Tab 1: Templates ----------
    with tab1:
        st.subheader("Create / Save a Message Template")
        title = st.text_input("Template Title", value="Welcome Message")
        body = st.text_area(
            "Message Body (use placeholders: {first}, {last}, {name}, {phone}, {email}, {tags}, {date})",
            value="Leader {first}, welcome to APLGO! Today is {date}. Your tag(s): {tags}. Let's win!"
        )
        if st.button("Save Template"):
            execute("INSERT INTO messages(title, body) VALUES(?,?)", (title, body))
            st.success("Template saved.")
        st.write("Saved Templates")
        tmpl_df = fetch_df("SELECT id, title, body, created_at FROM messages ORDER BY created_at DESC")
        st.dataframe(tmpl_df, use_container_width=True, height=300)

    # ---------- Tab 2: Target & Send ----------
    with tab2:
        st.subheader("Choose Target Group")
        tags_df = fetch_df("SELECT name FROM tags ORDER BY name")
        selected_tags = st.multiselect("Send to contacts with ALL of these tags", tags_df["name"].tolist())

        if selected_tags:
            placeholders = ",".join(["?"] * len(selected_tags))
            q = f"""
                SELECT c.* FROM contacts c
                JOIN contact_tags ct ON ct.contact_id = c.id
                JOIN tags t ON t.id = ct.tag_id
                WHERE t.name IN ({placeholders})
                GROUP BY c.id
                HAVING COUNT(DISTINCT t.name) = {len(selected_tags)}
                ORDER BY c.created_at DESC
            """
            targets = fetch_df(q, tuple(selected_tags))
        else:
            targets = fetch_df("SELECT * FROM contacts ORDER BY created_at DESC")

        st.write(f"Target contacts: {len(targets)}")

        tmpl_df = fetch_df("SELECT id, title, body FROM messages ORDER BY created_at DESC")
        pick = st.selectbox("Template", ["(Custom)"] + tmpl_df["title"].tolist())
        body_text = "" if pick == "(Custom)" else tmpl_df.loc[tmpl_df["title"] == pick, "body"].iloc[0]
        message = st.text_area("Message", value=body_text, height=150)

        if st.button("Generate WhatsApp Links"):
            rows = []
            for _, r in targets.iterrows():
                cid = int(r["id"])
                tag_list = get_contact_tags(cid)
                msg = substitute_placeholders(message, r.to_dict(), tag_list)
                link = phone_to_wa_link(r["phone"], msg)
                rows.append({
                    "first_name": r["first_name"],
                    "last_name": r["last_name"],
                    "phone": r["phone"],
                    "email": r["email"],
                    "tags": ", ".join(tag_list),
                    "message": msg,
                    "wa_link": link
                })

            out_df = pd.DataFrame(rows)
            st.success("Links generated. Click a link or a Send button to open WhatsApp.")

            # Table with clickable links (LinkColumn); if unavailable, fallback to plain table
            try:
                st.dataframe(
                    out_df[["first_name", "last_name", "phone", "tags", "message", "wa_link"]],
                    use_container_width=True,
                    height=420,
                    column_config={
                        "wa_link": st.column_config.LinkColumn(
                            "WhatsApp",
                            help="Open prefilled WhatsApp message",
                            display_text="Open in WhatsApp"
                        )
                    }
                )
            except Exception:
                # Fallback for very old Streamlit versions
                st.dataframe(out_df[["first_name", "last_name", "phone", "tags", "message", "wa_link"]],
                             use_container_width=True, height=420)

            st.markdown("#### Quick Send")
            for _, r in out_df.iterrows():
                label = f"Send to {r['first_name']} {r['last_name']} ({r['phone']})"
                st.link_button(label, r["wa_link"])

            st.download_button(
                "Download Links CSV",
                out_df.to_csv(index=False).encode("utf-8"),
                file_name="wa_links.csv",
                mime="text/csv"
            )

    # ---------- Tab 3: Survey ----------
    with tab3:
        st.subheader("Survey (Google Form–like)")
        s_df = fetch_df("SELECT id, name, config_json FROM surveys ORDER BY name")
        if s_df.empty:
            st.info("Create a survey on the Dashboard first.")
        else:
            names = s_df["name"].tolist()
            sname = st.selectbox("Survey", names)
            srow = s_df[s_df["name"] == sname].iloc[0]
            config = json.loads(srow["config_json"])

            st.write("**Fill the Survey (for members):**")
            answers = {}
            phone = st.text_input("Your Phone (include country code, e.g., 2776...)", max_chars=20)
            for q in config["questions"]:
                if q["type"] == "text":
                    answers[q["label"]] = st.text_input(q["label"])
                elif q["type"] == "select":
                    answers[q["label"]] = st.selectbox(q["label"], q["options"])
                elif q["type"] == "rating":
                    answers[q["label"]] = st.slider(q["label"], q["min"], q["max"], value=q["min"])

            if st.button("Submit Survey"):
                execute(
                    "INSERT INTO survey_responses(survey_id, phone, answers_json) VALUES(?,?,?)",
                    (int(srow["id"]), phone, json.dumps(answers))
                )
                st.success("Thank you! Response submitted.")
                cdf = fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,))
                if not cdf.empty:
                    link_contact_tags(int(cdf.iloc[0]["id"]), [sname])

            st.markdown("---")
            st.write("**Survey Responses**")
            rdf = fetch_df(
                "SELECT submitted_at, phone, answers_json FROM survey_responses WHERE survey_id = ? ORDER BY submitted_at DESC",
                (int(srow["id"]),)
            )
            if not rdf.empty:
                expanded = []
                for _, rr in rdf.iterrows():
                    ans = json.loads(rr["answers_json"])
                    row = {"submitted_at": rr["submitted_at"], "phone": rr["phone"]}
                    row.update(ans)
                    expanded.append(row)
                st.dataframe(pd.DataFrame(expanded), use_container_width=True, height=300)
            else:
                st.write("No responses yet.")

# ============================== Import / Export ==============================

elif page == "Import / Export":
    st.title("📥 Import / Export")
    kpi_cards()

    st.subheader("Download CSV Template (minimal)")
    template = pd.DataFrame({
        "name": ["John Doe"],
        "phone": ["27760000000"],
        "tags": ["Prospect|KZN"],
        "email": [""],
        "date": [datetime.now().strftime("%Y-%m-%d")]
    })
    st.download_button(
        "Download contacts_template.csv",
        template.to_csv(index=False).encode("utf-8"),
        file_name="contacts_template.csv",
        mime="text/csv"
    )

    st.divider()
    st.subheader("Import Contacts (CSV or Excel) with Mapping")
    st.caption(
        "Map your columns to: **Name**, **Phone**, **Tags**, (optional) **Email**, **Date**. "
        "Accepts Name OR First/Last. Phone can be 'phone', 'mobile', 'cell'. Tags: pipe `|` or commas."
    )

    upl = st.file_uploader("Upload file", type=["csv", "xlsx"])
    if upl is not None:
        try:
            if upl.name.lower().endswith(".xlsx"):
                df_raw = pd.read_excel(upl, dtype=str).fillna("")
            else:
                df_raw = pd.read_csv(upl, dtype=str).fillna("")
        except Exception as e:
            st.error(f"Could not read file: {e}")
            df_raw = pd.DataFrame()

        if not df_raw.empty:
            st.write("Preview:")
            st.dataframe(df_raw.head(20), use_container_width=True, height=280)

            cols = df_raw.columns.tolist()

            def guess(options, keys):
                keys = [k.lower() for k in keys]
                # exact match
                for c in options:
                    if c.lower() in keys:
                        return c
                # partial match
                for c in options:
                    lc = c.lower()
                    if any(k in lc for k in keys):
                        return c
                return "(None)"

            name_col = st.selectbox(
                "Name column", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["name", "full name", "fullname"])) if cols else 0
            )
            first_col = st.selectbox(
                "First name column (optional)", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["first", "first_name", "firstname"])) if cols else 0
            )
            last_col = st.selectbox(
                "Last name column (optional)", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["last", "last_name", "lastname", "surname"])) if cols else 0
            )
            phone_col = st.selectbox(
                "Phone column *", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["phone", "mobile", "cell", "msisdn", "whatsapp"])) if cols else 0
            )
            tags_col = st.selectbox(
                "Tags column", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["tags", "tag", "label", "labels", "group"])) if cols else 0
            )
            email_col = st.selectbox(
                "Email column (optional)", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["email", "e-mail"])) if cols else 0
            )
            date_col = st.selectbox(
                "Date column (optional)", ["(None)"] + cols,
                index=(["(None)"] + cols).index(guess(cols, ["date", "created", "timestamp"])) if cols else 0
            )

            go = st.button("Import Now")
            if go:
                if phone_col == "(None)":
                    st.error("Phone column is required. Please select it.")
                else:
                    results = []
                    inserted = updated = skipped = 0

                    for _, r in df_raw.iterrows():
                        # names
                        first = last = ""
                        if first_col != "(None)":
                            first = str(r.get(first_col, "")).strip()
                        if last_col != "(None)":
                            last = str(r.get(last_col, "")).strip()
                        if not (first or last) and name_col != "(None)":
                            full = str(r.get(name_col, "")).strip()
                            first, last = split_full_name(full)

                        phone = str(r.get(phone_col, "")).strip()
                        email = str(r.get(email_col, "")).strip() if email_col != "(None)" else ""
                        tags = normalize_tags(str(r.get(tags_col, ""))) if tags_col != "(None)" else []
                        _date = str(r.get(date_col, "")).strip() if date_col != "(None)" else ""

                        if not phone:
                            skipped += 1
                            results.append({"name": f"{first} {last}".strip(), "phone": phone, "status": "skipped: missing phone"})
                            continue

                        exist = fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,))
                        try:
                            if exist.empty:
                                execute(
                                    "INSERT INTO contacts(first_name, last_name, phone, email) VALUES(?,?,?,?)",
                                    (first, last, phone, email)
                                )
                                new_id = int(fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,)).iloc[0]["id"])
                                if tags:
                                    link_contact_tags(new_id, tags)
                                inserted += 1
                                results.append({"name": f"{first} {last}".strip(), "phone": phone, "status": "inserted"})
                            else:
                                cid = int(exist.iloc[0]["id"])
                                execute("UPDATE contacts SET first_name=?, last_name=?, email=? WHERE id=?",
                                        (first, last, email, cid))
                                if tags:
                                    link_contact_tags(cid, tags)
                                updated += 1
                                results.append({"name": f"{first} {last}".strip(), "phone": phone, "status": "updated"})
                        except Exception as e:
                            skipped += 1
                            results.append({"name": f"{first} {last}".strip(), "phone": phone, "status": f"error: {e}"})

                    rep = pd.DataFrame(results)
                    st.success(f"Import finished. {len(rep)} rows • {inserted} inserted • {updated} updated • {skipped} skipped.")
                    st.dataframe(rep, use_container_width=True, height=320)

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
        st.download_button(
            "Download contacts_export.csv",
            edf.to_csv(index=False).encode("utf-8"),
            file_name="contacts_export.csv",
            mime="text/csv"
        )
    else:
        st.info("No contacts yet.")

# ============================== Contacts ==============================

elif page == "Contacts":
    st.title("👥 Contacts")
    kpi_cards()

    st.subheader("Add / Edit Contact")
    with st.form("contact_form", clear_on_submit=True):
        first = st.text_input("First Name")
        last = st.text_input("Last Name")
        phone = st.text_input("Mobile (country code, e.g., 2776...)")
        email = st.text_input("Email")
        tags_input = st.text_input("Tags (pipe-separated, e.g., Prospect|KZN)")
        submitted = st.form_submit_button("Save Contact")
        if submitted:
            if not phone:
                st.error("Phone is required (unique).")
            else:
                exist = fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,))
                if exist.empty:
                    execute("INSERT INTO contacts(first_name, last_name, phone, email) VALUES(?,?,?,?)",
                            (first, last, phone, email))
                    cid = int(fetch_df("SELECT id FROM contacts WHERE phone = ?", (phone,)).iloc[0]["id"])
                else:
                    cid = int(exist.iloc[0]["id"])
                    execute("UPDATE contacts SET first_name=?, last_name=?, email=? WHERE id=?",
                            (first, last, email, cid))
                tags = [t.strip() for t in tags_input.split("|") if t.strip()]
                if tags:
                    link_contact_tags(cid, tags)
                st.success("Saved.")

    st.subheader("All Contacts")

    # Search & tag filter
    search_query = st.text_input("🔎 Search by name, tag, or phone", placeholder="e.g., Prospect / Thabo / 2776")
    tags_df = fetch_df("SELECT name FROM tags ORDER BY name")
    tag_filter = st.multiselect("Filter by tag(s)", tags_df["name"].tolist())

    df = fetch_df("SELECT id, first_name, last_name, phone, email, created_at FROM contacts ORDER BY created_at DESC")
    if not df.empty:
        df["name"] = (df["first_name"].fillna("") + " " + df["last_name"].fillna("")).str.strip()
        df["tags"] = df["id"].apply(lambda x: ", ".join(get_contact_tags(int(x))))

        if search_query:
            q = str(search_query).strip()
            mask = (
                df["name"].str.contains(q, case=False, na=False)
                | df["tags"].str.contains(q, case=False, na=False)
                | df["phone"].astype(str).str.contains(q, case=False, na=False)
            )
            df = df[mask]

        if tag_filter:
            for t in tag_filter:
                df = df[df["tags"].str.contains(rf"(^|,\s*){re.escape(t)}($|,\s*)", case=False, na=False)]

        st.dataframe(df[["name", "phone", "email", "tags", "created_at"]], use_container_width=True, height=420)

        st.write("Delete a contact (by phone):")
        del_phone = st.text_input("Phone to delete", key="del_phone")
        if st.button("Delete"):
            execute("DELETE FROM contacts WHERE phone = ?", (del_phone,))
            st.success("Deleted if existed.")
            st.rerun()
    else:
        st.info("No contacts yet.")
