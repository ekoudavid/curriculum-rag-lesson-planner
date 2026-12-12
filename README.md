# Curriculum RAG Lesson Planner

A retrieval-augmented generation (RAG) assistant that helps secondary-school teachers prepare lesson plans from a Leadership and Discipleship (L&D) curriculum for Senior 5 and Senior 6.

A teacher picks a lesson, sets the class length and class size, and adds notes about their class. The assistant pulls that lesson from the curriculum and writes a lesson plan in the school's standard format. Every point cites the curriculum section it came from.

## Why it exists

The instructor manuals already contain full 120-minute lessons. Teachers often need something different: an 80-minute period, a class of 50, a plan that responds to something that happened in school that week, or help finding which lesson covers a topic. This tool adapts the curriculum to those needs without inventing content.

## How it works

```
Word/PDF curriculum
      │  1. Split by lesson (Heading 1) and section (Heading 2); tables kept row by row
      ▼
~1,600 labelled chunks  (class · document type · lesson · section)
      │  2. Embed with BAAI/bge-small-en-v1.5, store in Chroma (local)
      ▼
Teacher picks a lesson + class length + notes
      │  3. Retrieve ALL sections of that lesson (metadata filter)
      │     + matching Student Handbook sections (de-duplicated)
      │     + a few related chunks from other lessons (semantic search)
      ▼
Gemini writes the plan in the standard format
      │  4. Every point cites a numbered source; teacher-note content is labelled
      ▼    "Teacher's addition - not in curriculum"
Lesson plan → chat revisions → Word download
```

### Design choices

| Choice | Reason |
|---|---|
| Teacher selects the lesson rather than typing a free question | Retrieval always gets the complete lesson, which cuts out missing sections and invented content |
| Chunk by the document's own headings | Sections such as "Class Timeline" and "Assessment" stay whole and are easy to cite |
| Tables converted to `Header: value` rows | Timings, methods and activities stay together |
| Student Handbook chunks de-duplicated against the manual | No repeated content in the prompt |
| Strict citation and labelling rules in the prompt | Teachers can check every point against the manual |
| Model picked automatically from what the API key allows | Works on the Gemini free tier and skips models that have run out of quota |

## What's in this repo

| File | What it does |
|---|---|
| `lesson_plan_rag.ipynb` | Step-by-step notebook: read and chunk, build the database, search, generate, export to Word, launch the teacher page |
| `app.py` | Streamlit teacher page: lesson dropdowns, plan generation, chat revisions, Word download, topic search |
| `requirements.txt` | Python packages |

The curriculum documents and the search database are **not** included. They belong to the school.

## Run it

1. Install the packages: `pip install -r requirements.txt` (or run Step 1 of the notebook).
2. Put the curriculum files (`.docx` / `.pdf`) in a `curriculum/` folder next to the notebook, and list them in Step 2.
3. Get a free Gemini API key from Google AI Studio.
4. Open `lesson_plan_rag.ipynb` and run all cells. Paste the key when asked. The key is never written to the notebook.
5. Step 10 opens the teacher page at `http://localhost:8501`.

## Limitations and next steps

- The Gemini free tier may use requests to improve Google's products. Use a paid tier or the offline option for sensitive material.
- The page runs while the notebook is open. A standalone deployment is a next step.
- Planned: a fully offline version with Ollama, and an evaluation set comparing generated plans with the manual.

## Tech

Python · python-docx · pypdf · sentence-transformers (bge-small) · ChromaDB · Google Gemini API · Streamlit · pandas

---
Built by David Ekou, MEAL Officer and AI & Data Science student.
