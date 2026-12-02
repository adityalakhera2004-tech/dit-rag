import base64
import html
import traceback
from pathlib import Path

import streamlit as st

from courses import COURSES
from llm import generate_stream
from rag import MIN_SIMILARITY, NOT_FOUND, finish, prepare
from search import get_model

st.set_page_config(page_title="DIT University Course Q&A", page_icon="📚",
                   layout="centered", initial_sidebar_state="expanded")

ROOT = Path(__file__).resolve().parent.parent
LOGO_PATH = ROOT / "assets" / "dit_logo.png"       # full logo (sidebar, hero)
MARK_PATH = ROOT / "assets" / "dit_mark.png"       # small square mark (chat avatar)

# Starter questions shown as cards on the empty screen: (course, question)
EXAMPLE_QUESTIONS = [
    ("CSN401", "What is a lexeme?"),
    ("CSN401", "What are the phases of a compiler?"),
    ("CSN441", "What are the prerequisites for CSN 441?"),
    ("CSN441", "What is the Hebbian learning rule?"),
]

BUSY = "Sorry, the answer service is busy right now. Please try again in a minute."
ERROR = "Sorry, something went wrong while answering. Please try again."
NO_CITATION_NOTE = "This answer has no source citations, so double-check it against your notes."

# Why an answer was refused before the LLM was called (keys = result["refused"])
GUARDRAILS = {
    "empty question":    ("Input check", "Rejected before searching."),
    "question too long": ("Input check", "Rejected before searching, to keep prompts small."),
    "unknown course":    ("Unknown course", "That course code isn't in the index, so nothing was searched."),
    "low similarity":    ("Low retrieval confidence", None),   # detail filled in with the score
}

# ---------- Styling ----------
CSS = """
<style>
:root {
  --dit-blue: #2B95E8; --dit-blue-2: #3898EC; --steel: #6CB8F6;
  --slate: #94A3B8; --ice: #E2E8F0; --text: #F8FAFC;
  --bg: #0D1015; --bg-2: #14181F; --card: #1A202C; --border: #262F3F;
  --amber: #F5B544; --red: #F87171; --green: #4ADE80;
}
.stApp {
  background: radial-gradient(900px 420px at 50% -8%, rgba(43,149,232,0.14), transparent 65%), var(--bg);
}
[data-testid="stHeader"] { background: transparent; }
.block-container { max-width: 880px; padding-top: 2.2rem; padding-bottom: 6rem; }

/* Sidebar */
section[data-testid="stSidebar"] { background: var(--bg-2); border-right: 1px solid var(--border); }
.side-brand { display: flex; align-items: center; gap: .7rem; margin: .2rem 0 1.2rem; }
.side-brand img { height: 48px; }
.side-title { font-weight: 700; color: var(--text); font-size: 1rem; line-height: 1.2; }
.side-sub { color: var(--slate); font-size: .75rem; }
.side-label { color: var(--slate); font-size: .7rem; font-weight: 700; letter-spacing: .08em;
  text-transform: uppercase; margin: 1.3rem 0 .5rem; }
.side-text { color: var(--ice); font-size: .85rem; line-height: 1.5; }
.course-row { display: flex; align-items: center; gap: .55rem; margin-bottom: .45rem; }
.course-name { color: var(--ice); font-size: .83rem; }
.tip { background: rgba(43,149,232,.08); border: 1px solid rgba(43,149,232,.25); border-radius: 10px;
  padding: .65rem .75rem; color: var(--ice); font-size: .8rem; line-height: 1.45; }
.st-key-clear button { width: 100%; background: transparent; border: 1px solid var(--border);
  color: var(--slate); border-radius: 10px; }
.st-key-clear button:hover { border-color: var(--red); color: var(--red); }

/* Logo fallback badge (used when assets/dit_logo.png is missing) */
.logo-fallback { display: inline-flex; align-items: center; justify-content: center; border-radius: 50%;
  background: radial-gradient(circle at 30% 30%, var(--steel), var(--dit-blue)); color: #fff;
  font-weight: 800; letter-spacing: .04em; }

/* Hero (empty state) */
.hero { text-align: center; padding: 2.2rem 0 1.4rem; }
.hero img { height: 120px; margin-bottom: 1.1rem; }
.hero .logo-fallback { margin-bottom: 1.1rem; }
.eyebrow { display: inline-block; margin-bottom: .9rem; }
.hero-title { font-size: 2.15rem; font-weight: 750; color: var(--text); letter-spacing: -.02em; }
.hero-title span { color: var(--dit-blue); }
.hero-sub { color: var(--slate); font-size: 1rem; margin-top: .5rem; }
.starter-label { color: var(--slate); font-size: .75rem; font-weight: 700; letter-spacing: .08em;
  text-transform: uppercase; margin: 1.2rem 0 .6rem; }
.st-key-starters button { width: 100%; min-height: 76px; background: var(--card);
  border: 1px solid var(--border); border-radius: 14px; color: var(--ice); text-align: left;
  justify-content: flex-start; padding: .9rem 1rem; transition: all .15s ease; }
.st-key-starters button:hover { border-color: var(--dit-blue); color: var(--text);
  box-shadow: 0 0 0 1px var(--dit-blue) inset, 0 6px 20px rgba(43,149,232,.15); transform: translateY(-1px); }
.st-key-starters button p { font-size: .92rem; }

/* Pills and badges */
.pill { display: inline-flex; align-items: center; gap: .3rem; padding: .15rem .6rem; border-radius: 999px;
  font-size: .72rem; font-weight: 650; border: 1px solid; white-space: nowrap; margin: 0 .3rem .3rem 0; }
.pill-blue  { color: var(--steel); background: rgba(43,149,232,.12); border-color: rgba(43,149,232,.38); }
.pill-slate { color: var(--ice);   background: rgba(148,163,184,.10); border-color: rgba(148,163,184,.25); }
.pill-green { color: var(--green); background: rgba(74,222,128,.10); border-color: rgba(74,222,128,.30); }

/* Follow-up badge (multi-turn context) */
.followup { display: flex; gap: .5rem; align-items: flex-start; background: rgba(43,149,232,.08);
  border: 1px solid rgba(43,149,232,.30); border-radius: 10px; padding: .5rem .75rem; margin-bottom: .6rem;
  font-size: .82rem; color: var(--ice); }
.followup b { color: var(--steel); white-space: nowrap; }

/* Guardrail callouts */
.guard { border: 1px solid rgba(245,181,68,.35); border-left: 3px solid var(--amber);
  background: rgba(245,181,68,.07); border-radius: 10px; padding: .7rem .9rem; margin: .3rem 0 .5rem; }
.guard-title { color: var(--amber); font-size: .78rem; font-weight: 700; letter-spacing: .03em; margin-bottom: .25rem; }
.guard-body { color: var(--text); font-size: .92rem; }
.guard-detail { color: var(--slate); font-size: .78rem; margin-top: .3rem; }
.warn { border: 1px solid rgba(248,113,113,.35); border-left: 3px solid var(--red);
  background: rgba(248,113,113,.07); border-radius: 10px; padding: .55rem .85rem; margin: .4rem 0;
  color: var(--ice); font-size: .82rem; }

/* Source cards */
.src-card { background: var(--bg-2); border: 1px solid var(--border); border-radius: 12px;
  padding: .7rem .9rem; margin-bottom: .55rem; }
.src-card.cited { border-left: 3px solid var(--dit-blue); }
.src-head { display: flex; justify-content: space-between; align-items: baseline; gap: .6rem; }
.src-file { color: var(--text); font-weight: 650; font-size: .88rem; word-break: break-all; }
.src-num { color: var(--dit-blue); font-weight: 800; margin-right: .35rem; }
.src-pages { color: var(--steel); font-size: .78rem; white-space: nowrap; }
.src-badges { margin: .45rem 0 .15rem; }
.src-preview { color: var(--slate); font-size: .8rem; line-height: 1.5; }

/* Meta row under each answer */
.meta { margin-top: .5rem; }

/* Chat input */
[data-testid="stChatInput"] { border-radius: 16px; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ---------- Small HTML helpers ----------
def esc(text):
    return html.escape(str(text))


def pill(text, kind="slate"):
    return f'<span class="pill pill-{kind}">{esc(text)}</span>'


def show_html(markup):
    st.markdown(markup, unsafe_allow_html=True)


@st.cache_data
def logo_base64():
    """The DIT logo as base64 text, or None if the file isn't there."""
    if LOGO_PATH.exists():
        return base64.b64encode(LOGO_PATH.read_bytes()).decode()
    return None


def logo_html(height):
    data = logo_base64()
    if data:
        return f'<img src="data:image/png;base64,{data}" alt="DIT University logo">'
    size = f"width:{height}px;height:{height}px;font-size:{height // 3}px"
    return f'<div class="logo-fallback" style="{size}">DIT</div>'


def describe_source(src):
    """'CSN441_notes_unit3.pdf' -> ('CSN441', 'Notes', 'Unit 3')."""
    stem = src.get("source", "").rsplit(".", 1)[0]
    parts = stem.split("_")
    course = parts[0].upper() if parts else ""
    doc_type = parts[1].capitalize() if len(parts) > 1 else ""
    unit = parts[2].lower().replace("unit", "Unit ") if len(parts) > 2 else ""
    return course, doc_type, unit


# ---------- Load the embedding model once ----------
@st.cache_resource
def warm_up():
    """Load the embedding model once when the app starts, not on every question."""
    get_model()
    return True


warm_up()

if "messages" not in st.session_state:
    st.session_state.messages = []

# ---------- Sidebar ----------
with st.sidebar:
    show_html(f'<div class="side-brand">{logo_html(48)}<div>'
              f'<div class="side-title">DIT Course Q&amp;A</div>'
              f'<div class="side-sub">RAG over course notes</div></div></div>')

    options = ["Auto-detect from question"] + [f"{code} – {name}" for code, name in COURSES.items()]
    choice = st.selectbox("Course filter", options)
    course = None if choice.startswith("Auto") else choice.split(" ")[0]

    show_html('<div class="side-label">Courses covered</div>' + "".join(
        f'<div class="course-row">{pill(code, "blue")}<span class="course-name">{esc(name)}</span></div>'
        for code, name in COURSES.items()))

    show_html('<div class="side-label">About</div>'
              '<div class="side-text">Answers come <b>only</b> from DIT course notes. Every claim is '
              'cited with the file and page, and off-topic questions are refused instead of guessed.</div>')

    show_html('<div class="side-label">Tip</div>'
              '<div class="tip">Ask a follow-up like <b>"give me an example"</b>. The bot links it to '
              'your previous question automatically.</div>')

    st.write("")
    if st.button("🗑️ Clear chat", key="clear"):
        st.session_state.messages = []
        st.rerun()


# ---------- Answer pieces ----------
def show_follow_up(search_question):
    show_html(f'<div class="followup"><b>🔗 Follow-up · searched as:</b>'
              f'<span>{esc(search_question)}</span></div>')


def show_guardrail(result):
    """Styled callout for answers refused before the LLM. Returns True if it handled the message."""
    reason = result.get("refused")
    if reason not in GUARDRAILS:
        return False
    title, detail = GUARDRAILS[reason]
    if reason == "low similarity":
        detail = (f"Best match scored {result['top_similarity']} (threshold {MIN_SIMILARITY}), "
                  f"so the bot refused before calling the LLM.")
    show_html(f'<div class="guard"><div class="guard-title">🛡️ GUARDRAIL · {esc(title).upper()}</div>'
              f'<div class="guard-body">{esc(result["answer"])}</div>'
              f'<div class="guard-detail">{esc(detail)}</div></div>')
    return True


def show_notes(result):
    """Grounding checks on an LLM answer."""
    if result.get("refused") is not None:
        return
    if result["answer"].strip() == NOT_FOUND:
        show_html('<div class="guard"><div class="guard-title">🛡️ GROUNDED REFUSAL</div>'
                  '<div class="guard-detail">The retrieved notes didn\'t contain the answer, '
                  'so the model said so instead of guessing.</div></div>')
    elif not result["cited"]:
        show_html(f'<div class="warn">⚠️ {esc(NO_CITATION_NOTE)}</div>')
    if result["invalid_citations"]:
        show_html(f'<div class="warn">⚠️ Citation check: the answer cited source numbers that '
                  f'don\'t exist ({esc(result["invalid_citations"])}).</div>')


def show_sources(result):
    sources = result.get("sources") or []
    if not sources:
        return
    cited = set(result["cited"])
    with st.expander(f"📄 Sources · {len(cited)} cited of {len(sources)} retrieved"):
        for s in sorted(sources, key=lambda s: (s["n"] not in cited, s["n"])):
            course_code, doc_type, unit = describe_source(s)
            pages = s["label"].split(", ", 1)[1] if ", " in s["label"] else ""
            badges = [pill("cited", "green") if s["n"] in cited else pill("retrieved", "slate")]
            if course_code:
                badges.append(pill(course_code, "blue"))
            if doc_type:
                badges.append(pill(doc_type))
            if unit:
                badges.append(pill(unit))
            badges.append(pill(f"RRF {s['score']:.4f}"))
            preview = s.get("preview", "")
            preview_html = f'<div class="src-preview">{esc(preview)}…</div>' if preview else ""
            card_class = "src-card cited" if s["n"] in cited else "src-card"
            show_html(f'<div class="{card_class}"><div class="src-head">'
                      f'<span class="src-file"><span class="src-num">[{s["n"]}]</span>'
                      f'{esc(s.get("source") or s["label"])}</span>'
                      f'<span class="src-pages">{esc(pages)}</span></div>'
                      f'<div class="src-badges">{"".join(badges)}</div>{preview_html}</div>')


def show_meta(result):
    badges = [pill(f"course: {result['course'] or 'all'}", "blue")]
    if result["top_similarity"] is not None:
        badges.append(pill(f"top similarity {result['top_similarity']}"))
    if result.get("follow_up"):
        badges.append(pill("multi-turn", "blue"))
    if result["model"]:
        badges.append(pill(result["model"].split("/")[-1].replace(":free", "")))
    show_html(f'<div class="meta">{"".join(badges)}</div>')


def show_after_answer(result):
    """Everything under the answer text: checks, sources, meta."""
    show_notes(result)
    show_sources(result)
    show_meta(result)


def show_saved_answer(msg):
    """Redraw an earlier assistant message from session state."""
    result = msg.get("result")
    if not result:                                  # busy / error messages
        st.markdown(msg["content"])
        return
    if result["refused"] == "small talk":
        st.markdown(msg["content"])
        return
    if result.get("follow_up") and result.get("search_question"):
        show_follow_up(result["search_question"])
    if not show_guardrail(result):
        st.markdown(msg["content"])
    show_after_answer(result)


def last_answered_turn():
    """The most recent question the bot actually answered (not refused), or None."""
    for msg in reversed(st.session_state.messages):
        result = msg.get("result")
        if msg["role"] == "assistant" and result and result["refused"] is None:
            return {"question": msg["question"], "answer": result["answer"],
                    "course": result["course"]}
    return None


# ---------- Main page ----------
typed = st.chat_input("Ask about your course notes...")
question = typed or st.session_state.pop("pending_question", None)

if not st.session_state.messages and not question:
    show_html(f'<div class="hero">{logo_html(110)}<br>'
              f'<span class="eyebrow">{pill("Retrieval-augmented · cited answers", "blue")}</span>'
              f'<div class="hero-title">DIT University <span>Course Q&amp;A</span></div>'
              f'<div class="hero-sub">Answers from your course handouts and slides, '
              f'with the exact file and page for every claim.</div></div>')
    show_html('<div class="starter-label">Try one of these</div>')
    with st.container(key="starters"):
        cols = st.columns(2)
        for i, (code, text) in enumerate(EXAMPLE_QUESTIONS):
            if cols[i % 2].button(f"{text}  \n:gray[{code} · {COURSES.get(code, '')}]",
                                  key=f"starter_{i}"):
                st.session_state.pending_question = text
                st.rerun()

ASSISTANT_AVATAR = str(MARK_PATH) if MARK_PATH.exists() else "🎓"

for msg in st.session_state.messages:
    avatar = ASSISTANT_AVATAR if msg["role"] == "assistant" else "🧑‍🎓"
    with st.chat_message(msg["role"], avatar=avatar):
        if msg["role"] == "assistant":
            show_saved_answer(msg)
        else:
            st.markdown(msg["content"])

if question:
    previous = last_answered_turn()                 # look BEFORE adding the new question
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user", avatar="🧑‍🎓"):
        st.markdown(question)

    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        result = None
        try:
            with st.spinner("Searching your notes..."):
                prepared = prepare(question, course, previous)
                if not prepared["done"]:
                    model, pieces = generate_stream(prepared["prompt"])

            if prepared["done"]:                    # answered without the LLM
                result = prepared["done"]
                text = result["answer"]
                if result["refused"] == "small talk" or not show_guardrail(result):
                    st.markdown(text)
            else:                                   # stream the LLM answer word by word
                if prepared["follow_up"]:
                    show_follow_up(prepared["search_question"])
                text = st.write_stream(pieces)
                result = finish(prepared, text, model)
        except RuntimeError:                        # every model was busy
            text = BUSY
            st.markdown(text)
        except Exception:                           # last-resort safety net
            traceback.print_exc()                   # full error goes to the server logs, never to the student
            text = ERROR
            st.markdown(text)

        if result and result["refused"] != "small talk":
            show_after_answer(result)

    st.session_state.messages.append({"role": "assistant", "content": text,
                                      "result": result, "question": question})
