"""L&D Lesson Plan Assistant - simple teacher page.

Run from the notebook (Step 10) or from this folder with:  streamlit run app.py
Uses the chroma_db database built by lesson_plan_rag.ipynb (Step 4).
"""
import io
import os
import re
from pathlib import Path

import chromadb
import docx
import streamlit as st
from docx.shared import Pt
from google import genai
from google.genai import types
from sentence_transformers import SentenceTransformer

DATA_DIR = Path(__file__).parent
DB_DIR = DATA_DIR / "chroma_db"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

st.set_page_config(page_title="L&D Lesson Plan Assistant", page_icon="📘", layout="wide")


# ---------- Loading (cached so it only happens once) ----------
@st.cache_resource(show_spinner="Loading the curriculum database...")
def load_store():
    embedder = SentenceTransformer("BAAI/bge-small-en-v1.5")
    collection = chromadb.PersistentClient(path=str(DB_DIR)).get_or_create_collection(
        "curriculum", metadata={"hnsw:space": "cosine"})
    return embedder, collection


@st.cache_data(show_spinner=False)
def lesson_list(_collection):
    metas = _collection.get(where={"doc_type": "Instructor's Manual"}, include=["metadatas"])["metadatas"]
    lessons = {}
    for m in metas:
        code = m["lesson_code"]
        if re.match(r"^S[56]", code) and code not in lessons:
            lessons[code] = m["lesson"]

    def order(code):
        m = re.match(r"S(\d)[._](\d+|Capstone)([a-z]?)", code)
        if not m:
            return (9, 999, "")
        num = 999 if m.group(2) == "Capstone" else int(m.group(2))
        return (int(m.group(1)), num, m.group(3))

    return {code: lessons[code] for code in sorted(lessons, key=order)}


@st.cache_resource(show_spinner="Connecting to Gemini...")
def connect_gemini(api_key):
    client = genai.Client(api_key=api_key)
    skip = ("image", "tts", "live", "audio", "embedding", "robotics", "computer-use")
    names = []
    for m in client.models.list():
        name = m.name.replace("models/", "")
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" in actions and "gemini" in name and "flash" in name and not any(x in name for x in skip):
            names.append(name)
    names = sorted(set(names), key=lambda n: ("preview" in n or "exp" in n, n))
    names = sorted(names, key=lambda n: n.split("-")[1] if len(n.split("-")) > 1 else "", reverse=True)
    for name in names:
        try:
            client.models.generate_content(model=name, contents="Reply with OK.")
            return client, name
        except Exception:
            continue
    return client, None


# ---------- Retrieval ----------
def search(embedder, collection, query, n=5, where=None):
    q = embedder.encode([QUERY_PREFIX + query], normalize_embeddings=True).tolist()
    res = collection.query(query_embeddings=q, n_results=n, where=where)
    return [{"text": d, **m, "score": round(1 - dist, 3)}
            for d, m, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])]


def lesson_sources(embedder, collection, code, notes="", n_related=4):
    own = collection.get(where={"lesson_code": code})
    rows = sorted(zip(own["ids"], own["documents"], own["metadatas"]), key=lambda r: r[0])
    manual = [(d, m) for _, d, m in rows if m["doc_type"] == "Instructor's Manual"]
    handbook = [(d, m) for _, d, m in rows if m["doc_type"] == "Student Handbook"]
    manual_text = " ".join(d for d, _ in manual)
    handbook = [(d, m) for d, m in handbook if d[:200] not in manual_text]
    title = manual[0][1]["lesson"]
    related = [h for h in search(embedder, collection, f"{title}. {notes}", n=15)
               if h["lesson_code"] not in (code, "General")][:n_related]
    return title, manual + handbook + [(h["text"], h) for h in related]


# ---------- Prompts ----------
PLAN_FORMAT = """Lesson details (title, class, time, value focus, materials)
Lesson Purpose
Learning Objectives and Performance Objectives
Key Scriptures
Key Terms
Class Timeline (a table: Time | Segment | Method | Description), fitted to the class length
Student Exercises (with what to look for)
Assessment (a table: Method | Type | Indicator of Mastery)
Instructor Preparation and Teaching Tips
Homework / Follow-up"""

SYSTEM_PROMPT = f"""You help Leadership and Discipleship (L&D) teachers prepare lesson plans.
Use ONLY the numbered curriculum sources you are given. Rules:
- Follow this standard LASS lesson plan format, as Markdown headings:
{PLAN_FORMAT}
- Fit the Class Timeline to the class length the teacher gives. If it is shorter than the manual's timeline,
  keep the core teaching and exercises, shorten or drop the rest, and say under the table what was dropped.
- Put source numbers like [2] after each point. Do not invent scriptures, quotes, readings, statistics or exercises.
- Anything that comes from the teacher's notes or requests (for example a situation at their school), and not from
  the sources, must be marked "(Teacher's addition - not in curriculum)" and must NOT carry a source number.
- If the sources do not contain the lesson at all, say so and stop.
- Write in plain, clear English for a teacher in a Ugandan or South Sudanese secondary school."""

REVISE_PROMPT = SYSTEM_PROMPT + """
You are now revising a lesson plan you already wrote. Apply the teacher's change request, keep everything else
the same, follow the same rules, and return the full updated plan."""


def format_sources(sources, code):
    blocks = []
    for i, (text, m) in enumerate(sources, start=1):
        tag = "RELATED LESSON" if m["lesson_code"] != code else m["doc_type"]
        blocks.append(f"[{i}] ({tag} | {m['lesson']} | {m['section']} | {m['source']})\n{text}")
    return "\n\n".join(blocks)


def generate(client, model, system, prompt):
    r = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system, max_output_tokens=6000, temperature=0.3))
    return r.text or ""


# ---------- Word export ----------
def _bold_runs(par, text):
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        par.add_run(part).bold = (i % 2 == 1)


def plan_to_docx(markdown_text):
    d = docx.Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    lines, i = markdown_text.splitlines(), 0
    while i < len(lines):
        line = lines[i].rstrip()
        if line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                table = d.add_table(rows=len(rows), cols=max(len(r) for r in rows))
                table.style = "Table Grid"
                for r, row in enumerate(rows):
                    for c, val in enumerate(row):
                        cell = table.cell(r, c)
                        cell.text = ""
                        _bold_runs(cell.paragraphs[0], val)
                        if r == 0:
                            for run in cell.paragraphs[0].runs:
                                run.bold = True
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            d.add_heading(m.group(2).replace("**", ""), level=min(len(m.group(1)), 3))
        elif re.match(r"^\s*[-*]\s+", line):
            _bold_runs(d.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*]\s+", "", line))
        elif re.match(r"^\s*\d+\.\s+", line):
            _bold_runs(d.add_paragraph(style="List Number"), re.sub(r"^\s*\d+\.\s+", "", line))
        elif line.strip() and line.strip() != "---":
            _bold_runs(d.add_paragraph(), line)
        i += 1
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---------- Page ----------
st.title("📘 L&D Lesson Plan Assistant")
st.caption("Builds lesson plans from the S5 and S6 Leadership and Discipleship curriculum. "
           "Always review a plan before teaching it.")

if not DB_DIR.exists():
    st.error("The curriculum database was not found. Run Step 4 of lesson_plan_rag.ipynb first.")
    st.stop()

embedder, collection = load_store()
lessons = lesson_list(collection)

# API key: from the environment (set by the notebook) or typed in the sidebar
with st.sidebar:
    st.header("Settings")
    api_key = os.environ.get("GEMINI_API_KEY") or st.text_input("Gemini API key", type="password")
    if not api_key:
        st.info("Enter the Gemini API key to start.")
        st.stop()
    client, model = connect_gemini(api_key)
    if model is None:
        st.error("No Gemini model worked with this key. Check the key or try again later.")
        st.stop()
    st.success(f"Connected ({model})")

    st.divider()
    st.subheader("🔎 Find a lesson by topic")
    topic = st.text_input("Topic or situation", placeholder="e.g. students cheating in exams")
    if topic:
        hits = search(embedder, collection, topic, n=25, where={"doc_type": "Instructor's Manual"})
        seen = []
        for h in hits:
            if h["lesson_code"] not in seen and h["lesson_code"] in lessons:
                seen.append(h["lesson_code"])
        for code in seen[:5]:
            st.write(f"**{lessons[code]}**")

left, right = st.columns([1, 2])

with left:
    st.subheader("1. Choose the lesson")
    cls = st.radio("Class", ["S5", "S6"], horizontal=True)
    options = [c for c in lessons if c.startswith(cls)]
    code = st.selectbox("Lesson", options, format_func=lambda c: lessons[c])
    minutes = st.slider("Class length (minutes)", 30, 120, 80, step=5)
    class_size = st.number_input("Class size", min_value=1, max_value=200, value=40)
    notes = st.text_area("Notes for this class (optional)",
                         placeholder="e.g. Some students fought in the dormitory last week. Include one role-play.")
    make = st.button("✨ Make lesson plan", type="primary", use_container_width=True)

if make:
    with st.spinner("Reading the curriculum and writing the plan (about 30 seconds)..."):
        title, sources = lesson_sources(embedder, collection, code, notes)
        request = (f"Make a lesson plan for {title}.\nClass length: {minutes} minutes.\n"
                   f"Class size: {class_size} students.\n" + (f"Teacher's notes: {notes}\n" if notes else ""))
        prompt = "CURRICULUM SOURCES:\n\n" + format_sources(sources, code) + "\n\nTEACHER REQUEST:\n" + request
        try:
            plan = generate(client, model, SYSTEM_PROMPT, prompt)
        except Exception as e:
            st.error(f"Gemini could not write the plan: {str(e)[:300]}")
            st.stop()
    st.session_state.update(plan=plan, sources=sources, code=code, title=title, minutes=minutes, chat=[])

with right:
    if "plan" not in st.session_state:
        st.info("Choose a lesson on the left and click **Make lesson plan**.")
    else:
        s = st.session_state
        st.subheader(f"2. Your plan: {s['title']} ({s['minutes']} min)")
        st.download_button("⬇️ Download as Word", plan_to_docx(s["plan"]),
                           file_name=f"Lesson_Plan_{s['code']}_{s['minutes']}min.docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        with st.container(border=True):
            st.markdown(s["plan"])
        with st.expander("Sources used"):
            for i, (_, m) in enumerate(s["sources"], start=1):
                st.write(f"[{i}] {m['source']} - {m['lesson']} - {m['section']}")

        st.subheader("3. Ask for changes")
        for turn in s["chat"]:
            st.chat_message(turn["role"]).write(turn["text"])
        change = st.chat_input("e.g. Make the role-play shorter and add a closing reflection question")
        if change:
            with st.spinner("Updating the plan..."):
                prompt = ("CURRICULUM SOURCES:\n\n" + format_sources(s["sources"], s["code"])
                          + "\n\nCURRENT LESSON PLAN:\n" + s["plan"]
                          + "\n\nTEACHER'S CHANGE REQUEST:\n" + change)
                try:
                    s["plan"] = generate(client, model, REVISE_PROMPT, prompt)
                    s["chat"] += [{"role": "user", "text": change},
                                  {"role": "assistant", "text": "Done. The plan above is updated."}]
                except Exception as e:
                    s["chat"] += [{"role": "user", "text": change},
                                  {"role": "assistant", "text": f"Sorry, that failed: {str(e)[:200]}"}]
            st.rerun()
