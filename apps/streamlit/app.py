"""AsrBrain chat (ChatGPT-style). Self-contained Streamlit fallback:
talks to the same src/ engine in-process (no API server required).

- No corpus-filter sidebar: release/platform asked back only when missing,
  module auto-detected with Confirm/Change, doctype fully automatic.
- Provider: local Ollama model picker + OpenAI-compatible cloud (GPT/Gemini/
  Opencode/Cloud) with session-only API key.
"""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (…/apps/streamlit/app.py → …/)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json
import os
import re
import streamlit as st
import streamlit.components.v1 as components

import importlib.util as _ilu

_THEME_SPEC = _ilu.spec_from_file_location("asr_theme", Path(__file__).with_name("theme.py"))
asr_theme = _ilu.module_from_spec(_THEME_SPEC)
_THEME_SPEC.loader.exec_module(asr_theme)


def _autoscroll():
    """ChatGPT-style follow: pin the view to the newest message after each run."""
    components.html(
        "<script>const el = window.parent.document.querySelector('section[data-testid=\"stMain\"]');"
        "if (el) el.scrollTop = el.scrollHeight;</script>", height=0)


def _render_mermaid_blocks(body: str) -> None:
    """Render ```mermaid fences as SVG via mermaid.js; rest as markdown.

    Graceful fallback: invalid syntax shows a copyable code block, never crashes.
    """
    import html as _html
    import uuid as _uuid
    parts = re.split(r"(```mermaid.*?```)", body, flags=re.I | re.S)
    if len(parts) == 1:
        st.markdown(body)
        return
    for part in parts:
        m = re.match(r"```mermaid\s+(.*?)```", part, flags=re.I | re.S)
        if not m:
            if part.strip():
                st.markdown(part)
            continue
        code = m.group(1).strip()
        # Mermaid uses <br/> for line breaks; LLMs often emit \\n which fails to parse.
        code = code.replace("\\n", "<br/>")
        # Quote labels containing spaces/parens/colons to avoid parser errors.
        def _quote(m):
            label = m.group(2)
            if any(ch in label for ch in "(: "):
                return f'{m.group(1)}["{label}"]'
            return m.group(0)
        code = re.sub(r"(\w+)\[([^\"\]\n]+)\]", _quote, code)
        # Auto-close any unclosed node labels (LLMs sometimes truncate).
        lines = []
        for line in code.splitlines():
            opens = line.count("[")
            closes = line.count("]")
            if opens > closes:
                line = line + ("]" * (opens - closes))
            lines.append(line)
        code = "\n".join(lines)
        if not code:
            continue
        uid = f"asr-mmd-{_uuid.uuid4().hex[:8]}"
        safe = _html.escape(code)
        _html_doc = """<div id="UID-wrap" style="border:1px solid #222D3F;border-radius:8px;
                background:#0D1320;padding:12px;overflow-x:auto;min-height:120px">
              <div id="UID-ph" style="font-family:monospace;font-size:12px;color:#00F5FF">
                Rendering diagram…</div>
              <pre id="UID-src" style="display:none">SAFE</pre>
            </div>
            <script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
            <script>
              (function(){
                var code = document.getElementById("UID-src").textContent;
                var wrap = document.getElementById("UID-wrap");
                var ph = document.getElementById("UID-ph");
                var src = document.getElementById("UID-src");
                function fallback(){
                  ph.style.color = "#F59E0B";
                  ph.textContent = "Diagram render failed - showing source:";
                  src.style.display = "block";
                  src.style.cssText = "background:#121824;color:#F1F5F9;padding:12px;"
                    + "border-radius:8px;overflow:auto;font-size:12px;white-space:pre-wrap;";
                }
                try {
                  mermaid.initialize({startOnLoad:false, theme:"dark",
                    themeVariables:{background:"#0D1320"}});
                  mermaid.render("UID", code).then(function(r){
                    wrap.innerHTML = r.svg;
                  }).catch(function(e){ fallback(); });
                } catch(e) { fallback(); }
              })();
            </script>""".replace("UID", uid).replace("SAFE", safe)
        components.html(_html_doc, height=420)


def _split_sources(content: str) -> tuple[str, str]:
    if "\n## Sources\n" in content:
        body, src = content.split("\n## Sources\n", 1)
        return body, src
    return content, ""


def _compact_sources(src: str) -> list[str]:
    """One line per [E#] block: file · pages · release · section."""
    lines: list[str] = []
    for block in re.split(r"(?m)^(?=\[E\d+\])", src):
        block = block.strip()
        if not block.startswith("["):
            continue
        label = block.split("\n", 1)[0].strip()
        pdf = re.search(r"Source:\s*(.+)", block)
        pages = re.search(r"Pages:\s*(\S+)", block)
        rel = re.search(r"Release:\s*(.+)", block)
        sec = re.search(r"Section:\s*(.+)", block)
        lines.append(f"{label} `{pdf.group(1).strip() if pdf else '?'}` "
                     f"p.{pages.group(1) if pages else '?'} · "
                     f"{(rel.group(1).strip() if rel else '').strip() or '?'} · "
                     f"{(sec.group(1).strip() if sec else '').strip() or '—'}")
    return lines

from src.config.settings import settings, TOKEN_CAPS
from src.indexing.hybrid import HybridIndex, db_fingerprint, load_chunks
from src.retrieval.pipeline import RetrievalPipeline
from src.workflows.stages import run_staged
from src.generation.providers import ProviderSpec, list_ollama_models
from src.chat.store import ChatStore, classify_outcome
from src.ingestion.pipeline import run as run_ingest

st.set_page_config(page_title="AsrBrain — Automotive Intelligence", page_icon="🚗", layout="wide")

# ---------------- theme preference (dark/light, survives restarts) ----------------
_UI_PREFS = ROOT / "data" / "canonical" / "ui_prefs.json"


def _load_theme() -> str:
    try:
        return json.loads(_UI_PREFS.read_text(encoding="utf-8")).get("theme", "dark")
    except Exception:
        return "dark"


if "theme" not in st.session_state:
    st.session_state.theme = _load_theme()
asr_theme.inject(st.session_state.theme)

store = ChatStore()

# ---------------- cached engine ----------------
@st.cache_resource
def _engine():
    chunks = load_chunks(settings.canonical_db)
    # Phase 2: staleness is proven by content fingerprint, not row count (same as API).
    fp_now = db_fingerprint(settings.canonical_db)
    try:
        idx = HybridIndex.load("data/indexes/hybrid")
        if getattr(idx, "meta_fingerprint", {}) != fp_now:
            raise ValueError("stale")
    except Exception:
        idx = HybridIndex()
        idx.build(chunks or [{"chunk_id": "empty", "normalized_text": "",
                              "section_title": "", "requirement_ids": [], "api_names": []}])
        idx.save("data/indexes/hybrid", fingerprint=fp_now)
    return RetrievalPipeline(idx, chunks)


def _spec_from_session() -> ProviderSpec:
    if st.session_state.get("provider") == "cloud":
        return ProviderSpec(kind="openai_compat",
                            model=st.session_state.get("cloud_model", "gpt-4o-mini"),
                            base_url=st.session_state.get("cloud_base", "https://api.openai.com/v1"),
                            api_key=st.session_state.get("cloud_key", ""),
                            timeout_s=180.0)
    models = list_ollama_models(settings.ollama_base_url)
    want = st.session_state.get("ollama_model", "")
    model = want if want in models else (models[0] if models else settings.llm_model)
    return ProviderSpec(kind="ollama", model=model, base_url=settings.ollama_base_url, timeout_s=180.0)


def _cite_labels(text: str) -> list[str]:
    return sorted({m.group(0) for m in re.finditer(r"\[E\d+\]", text or "")},
                  key=lambda s: int(s[2:-1]))

# ---------------- session ----------------
if "cid" not in st.session_state:
    convs = store.list()
    st.session_state.cid = convs[0]["id"] if convs else store.create()["id"]
if "provider" not in st.session_state:
    st.session_state.provider = "ollama"
if "editing" not in st.session_state:
    st.session_state.editing = {}

# per-conversation model: opening a chat restores the model it used last,
# so different AI models keep their own context and can start work separately
_cid_slots = store.get_slots(st.session_state.cid)
if st.session_state.get("_model_cid") != st.session_state.cid:
    st.session_state.provider = _cid_slots.get("provider", st.session_state.provider)
    for _k in ("ollama_model", "cloud_model", "cloud_base"):
        if _cid_slots.get(_k):
            st.session_state[_k] = _cid_slots[_k]
    st.session_state._model_cid = st.session_state.cid
    st.session_state.pop("last", None)
    st.session_state.pop("last_evidence", None)
    st.session_state.pop("last_followups", None)
    st.session_state.pop("clarify", None)

# ---------------- sidebar: conversations + settings ----------------
with st.sidebar:
    asr_theme.brand()
    _picked = st.radio("Appearance", ["🌙 Dark", "☀️ Light"], horizontal=True,
        index=0 if st.session_state.theme == "dark" else 1,
        label_visibility="collapsed", key="_theme_pick")
    _mode = "light" if "Light" in _picked else "dark"
    if _mode != st.session_state.theme:
        st.session_state.theme = _mode
        try:
            _UI_PREFS.parent.mkdir(parents=True, exist_ok=True)
            _UI_PREFS.write_text(json.dumps({"theme": _mode}), encoding="utf-8")
        except Exception:
            pass
        st.rerun()
    st.header("💬 Conversations")
    if st.button("＋ New conversation", use_container_width=True):
        st.session_state.cid = store.create()["id"]
        st.rerun()
    q = st.text_input("Search conversations", placeholder="filter…")
    for conv in store.list():
        if q and q.lower() not in (conv["title"] or "").lower():
            continue
        cols = st.columns([4, 1])
        label = ("▶ " if conv["id"] == st.session_state.cid else "") + (conv["title"] or "Untitled")[:34]
        if cols[0].button(label, key=f"open_{conv['id']}", use_container_width=True):
            st.session_state.cid = conv["id"]
            st.rerun()
        if cols[1].button("🗑", key=f"del_{conv['id']}"):
            store.delete(conv["id"])
            st.session_state.cid = (store.list() or [{"id": store.create()["id"]}])[0]["id"]
            st.rerun()
    with st.expander("Rename current"):
        cur = store.get(st.session_state.cid) or {}
        name = st.text_input("Title", cur.get("title", ""))
        if st.button("Save title") and name:
            store.patch(st.session_state.cid, title=name)
            st.rerun()
    if st.button("⑂ Fork with another model", use_container_width=True,
                 help="Same release/platform/module slots, fresh history — pick a different model below and start work."):
        src_slots = store.get_slots(st.session_state.cid)
        new = store.create((store.get(st.session_state.cid) or {}).get("title", "") + " (fork)")
        import json as _j2, sqlite3 as _s2
        _c = _s2.connect("data/canonical/chat.db")
        _c.execute("UPDATE conversations SET slots_json = ? WHERE id = ?",
                   (_j2.dumps({k: v for k, v in src_slots.items()
                               if k in ("releases", "platforms", "modules", "skip_clarify")}), new["id"]))
        _c.commit()
        _c.close()
        st.session_state.cid = new["id"]
        st.session_state._model_cid = ""
        st.rerun()
    with st.expander("💾 Session save / resume"):
        st.caption("Portable save file: messages + slots + model. Resume here or on another machine — no re-ingest, no lost context.")
        _bundle = store.export_bundle(st.session_state.cid)
        st.download_button("⬇ Save session (.json)", json.dumps(_bundle or {}, indent=2),
                           file_name="autosar_session.json", use_container_width=True)
        _up = st.file_uploader("Resume a saved session", type=["json"], key="bundle_up")
        if _up is not None and st.button("Load session"):
            try:
                _imp = store.import_bundle(json.loads(_up.read().decode()))
                st.session_state.cid = _imp["id"]
                st.session_state._model_cid = ""
                st.success(f"Resumed {_imp['imported_messages']} messages.")
                st.rerun()
            except Exception as e:
                st.error(f"Not a valid session file: {e}")
    st.divider()
    st.header("🤖 Model")
    st.session_state.provider = st.radio("Provider", ["ollama", "cloud"],
                                         format_func=lambda x: "Local Ollama" if x == "ollama" else "Cloud (API key)",
                                         horizontal=True)
    if st.session_state.provider == "ollama":
        models = list_ollama_models(settings.ollama_base_url)
        if models:
            st.session_state.ollama_model = st.selectbox("Ollama model", models)
        else:
            st.warning("Ollama unreachable — answers use cited extractive fallback.")
            st.session_state.ollama_model = st.text_input("Model name", settings.llm_model)
    else:
        st.session_state.cloud_base = st.text_input("Base URL (OpenAI-compatible)",
            st.session_state.get("cloud_base", "https://api.openai.com/v1"),
            help="OpenAI, Gemini OpenAI-compat endpoint, Opencode/Cloud, OpenRouter…")
        st.session_state.cloud_model = st.text_input("Model", st.session_state.get("cloud_model", "gpt-4o-mini"))
        st.session_state.cloud_key = st.text_input("API key", type="password",
            help="Kept in session memory only — never logged or saved.")
    st.subheader("Answer speed / depth")
    depth = st.radio("Evidence depth", ["Eco (4)", "Balanced (8)", "Deep (12)"], index=1,
                     help="Fewer passages = faster answers on CPU. Retrieval breadth is unchanged.")
    st.session_state.depth = {"Eco (4)": TOKEN_CAPS.get("eco", 4),
                              "Balanced (8)": TOKEN_CAPS.get("balanced", 8),
                              "Deep (12)": TOKEN_CAPS.get("deep", 12)}[depth]
    length = st.radio("Response length", ["Concise", "Standard", "Detailed"], index=1,
                      help=f"Token caps from config/generation.yaml: "
                           f"{TOKEN_CAPS.get('concise', 400)}/"
                           f"{TOKEN_CAPS.get('standard', 600)}/"
                           f"{TOKEN_CAPS.get('detailed', 1200)}. Configuration questions need room — "
                           f"Concise may cut long procedures short (the answer says so when it happens). "
                           f"Edit the file or the Token Config tab to change.")
    st.session_state.num_predict = {"Concise": TOKEN_CAPS.get("concise", 400),
                                    "Standard": TOKEN_CAPS.get("standard", 600),
                                    "Detailed": TOKEN_CAPS.get("detailed", 1200)}[length]
    with st.expander("Advanced overrides (optional)"):
        st.caption("Normally unnecessary: release/platform are asked back when missing, module auto-detected, document type automatic.")
        adv_rel = st.text_input("Force release (blank = auto)")
        adv_plat = st.selectbox("Force platform", ["", "Classic", "Adaptive", "Foundation"])
        adv_mod = st.text_input("Force module (blank = auto-detect)")
        skip_cl = st.checkbox("Answer generally without asking back", False)
        st.session_state.adv = {"rel": adv_rel, "plat": adv_plat, "mod": adv_mod, "skip": skip_cl}
    st.divider()
    st.header("🏷 Project scope")
    st.caption("Scopes every linked source below. Chat grounds answers in these files.")
    if "scope_type" not in st.session_state:
        st.session_state.scope_type = "project"
    if "scope_name" not in st.session_state:
        st.session_state.scope_name = "default"
    st.session_state.scope_type = st.selectbox(
        "Scope", ["project", "oem", "open_program", "customer", "customer_project", "generic"],
        index=["project", "oem", "open_program", "customer", "customer_project", "generic"].index(
            st.session_state.scope_type),
        help="project = your ECU project · oem = OEM-specific · open_program = open-source program · "
             "customer / customer_project = customer-specific · generic = reusable / common")
    st.session_state.scope_name = st.text_input("Scope name", st.session_state.scope_name,
        help="e.g. MyECU, Bosch, AUTOSAR-Open, CustomerX, CustomerX-BrakeECU, Common")
    st.session_state.tenant_id = st.text_input("Tenant", st.session_state.get("tenant_id", "default"))
    st.session_state.project_id = st.text_input("Project", st.session_state.get("project_id", "default"))
    st.divider()
    st.header("📄 Documents")
    up = st.file_uploader("Upload AUTOSAR PDF", type=["pdf"])
    if up is not None and st.button("Ingest upload"):
        dest = f"pdf/uploads/{up.name}"
        import os
        import time as _t
        os.makedirs("pdf/uploads", exist_ok=True)
        with open(dest, "wb") as f:
            f.write(up.getbuffer())
        prog = st.progress(0, text="Saving…")
        try:
            t0 = _t.time()
            with st.spinner("Parsing + chunking (full corpus re-index; time scales with corpus size)…"):
                prog.progress(30, text="Parsing PDF…")
                res = run_ingest(settings.pdf_dir, "data/canonical")
            prog.progress(70, text="Rebuilding index…")
            chunks = load_chunks(settings.canonical_db)
            idx = HybridIndex()
            idx.build(chunks)
            idx.save("data/indexes/hybrid", fingerprint=db_fingerprint(settings.canonical_db))
            _engine.clear()
            prog.progress(100, text="Done")
            st.success(f"Ingested {up.name} in {int(_t.time()-t0)}s — {res.get('documents', '?')} doc(s) indexed.")
        except Exception as e:
            st.error(f"Ingest failed: {e}")
    st.caption("Link project files (ARXML / configs / C-C++-Python code) so chat can answer from them:")
    proj_files = st.file_uploader("ARXML / config / code files", type=["arxml", "xml", "c", "h", "cpp", "hpp",
        "py", "json", "yaml", "yml", "toml", "ini", "cfg", "dbc", "txt", "md"],
        accept_multiple_files=True, key="proj_up")
    if proj_files and st.button("Link + index project files"):
        try:
            from src.ingestion import project_sources as _ps
            import time as _t2
            dest_dir = os.path.join("data", "sources", "uploads",
                                    st.session_state.get("scope_type", "project"),
                                    st.session_state.get("scope_name", "default"))
            os.makedirs(dest_dir, exist_ok=True)
            for pf in proj_files:
                with open(os.path.join(dest_dir, pf.name), "wb") as f:
                    f.write(pf.getbuffer())
            kind = "arxml" if all(n.name.lower().endswith((".arxml", ".xml")) for n in proj_files) else "mixed"
            rec = _ps.register_source(
                f"upload-{st.session_state.get('scope_name', 'default')}", dest_dir, kind=kind,
                scope_type=st.session_state.get("scope_type", "project"),
                scope_name=st.session_state.get("scope_name", "default"),
                tenant_id=st.session_state.get("tenant_id", "default"),
                project_id=st.session_state.get("project_id", "default"))
            res = _ps.ingest_source(rec["source_id"], settings.canonical_db)
            chunks = load_chunks(settings.canonical_db)
            idx = HybridIndex()
            idx.build(chunks)
            idx.save("data/indexes/hybrid", fingerprint=db_fingerprint(settings.canonical_db))
            _engine.clear()
            st.success(f"Indexed {res['files']} file(s) → {res['chunks']} chunks "
                       f"under [{rec['scope_type']}:{rec['scope_name']}]. Ask about them in Chat.")
        except Exception as e:
            st.error(f"Project ingest failed: {e}")
    conv_now = store.get(st.session_state.cid) or {"messages": []}
    md_now = "\n\n---\n\n".join(f"**{m['role']}**:\n\n{m['content']}" for m in conv_now["messages"])
    st.download_button("⬇ Export conversation (.md)", md_now or "No messages yet.",
                       file_name="conversation.md", use_container_width=True)

# ---------------- main chat ----------------
try:
    from src.system.context import build_self_context as _build_ctx
    _ctx = _build_ctx()
    with st.expander("System status", expanded=False):
        st.write(f"Profile: {_ctx['profile']} | Health: {_ctx['health']}")
        if _ctx.get("recommended_actions"):
            for _a in _ctx["recommended_actions"]:
                st.write(f"- {_a}")
        st.caption(f"LLM: {_ctx['models'].get('llm_model')} ({_ctx['models'].get('ollama', {}).get('status')})")
except Exception as _e:
    st.warning(f"System context unavailable: {_e}")

conv = store.get(st.session_state.cid) or {"messages": [], "slots": {}}
if not conv.get("messages"):
    _scope = f"{st.session_state.get('scope_type', 'project')}:{st.session_state.get('scope_name', 'default')}"
    try:
        from src.ingestion.project_sources import load_registry as _load_reg
        _nfiles = sum(int(s.get("files_indexed", 0)) for s in _load_reg())
    except Exception:
        _nfiles = 0
    asr_theme.hero(_scope, _nfiles)
    _chosen = asr_theme.quick_cards()
    if _chosen:
        st.session_state.pending = _chosen
        st.rerun()
else:
    st.markdown("### 🚗 AsrBrain Automotive Intelligence")
slots = conv.get("slots", {})

# resume persisted working context (evidence/trace/follow-ups survive restarts)
if "last" not in st.session_state:
    _last_asst = next((m for m in reversed(conv.get("messages", []))
                       if m["role"] == "assistant" and m.get("meta", {}).get("trace")), None)
    _meta = (_last_asst or {}).get("meta", {})
    st.session_state.last = {"trace": _meta.get("trace", {}), "llm": _meta.get("llm", ""),
                             "plan": _meta.get("plan", {}), "graph": _meta.get("graph", [])}
    st.session_state.last_evidence = _meta.get("evidence", [])
    st.session_state.last_followups = _meta.get("followups", [])

def _apply_clarify(text: str, slot: str = ""):
    """Fold a chip click / typed clarification reply into conversation slots, then re-ask."""
    import json as _j
    import sqlite3 as _s
    from src.retrieval.query_understanding import parse
    conv = store.get(st.session_state.cid) or {}
    msgs = conv.get("messages", [])
    last_user = next((m["content"] for m in reversed(msgs) if m["role"] == "user"), "")
    if slot == "modules" and text != "any release":
        merged = store.get_slots(st.session_state.cid)
        merged["modules"] = [text]
        merged["module_confirmed"] = True
    elif "any release" in text.lower():
        merged = store.get_slots(st.session_state.cid)
        merged["skip_clarify"] = True
    else:
        plan = parse(text)
        merged = store.merge_slots(st.session_state.cid, releases=plan.releases,
                                   platforms=plan.platforms, modules=plan.modules)
        if plan.modules:
            merged["module_confirmed"] = True
    c = _s.connect("data/canonical/chat.db")
    c.execute("UPDATE conversations SET slots_json = ? WHERE id = ?", (_j.dumps(merged), st.session_state.cid))
    c.commit()
    c.close()
    st.session_state.pop("clarify", None)
    st.session_state.pending = last_user
    st.rerun()


tab_chat, tab_ws, tab_ev, tab_trace, tab_graph, tab_src, tab_arxml, tab_tokens = st.tabs(
    ["Chat", "Workspace Chat", "Evidence", "Trace", "Graph", "Project Sources", "ARXML & Code", "Token Config"])
with tab_chat:
    for i, m in enumerate(conv.get("messages", [])):
        with st.chat_message(m["role"]):
            asr_theme.role_ribbon(m["role"], m.get("meta") if isinstance(m.get("meta"), dict) else {})
            if m["role"] == "assistant":
                body, src = _split_sources(m["content"])
                _render_mermaid_blocks(body)
                if src.strip():
                    with st.expander(f"📚 Sources ({len(_cite_labels(m['content']))})", expanded=False):
                        for line in _compact_sources(src):
                            st.markdown(f"- {line}")
            else:
                st.markdown(m["content"])
            if m["role"] == "assistant":
                c1, c2, c3 = st.columns([1, 1, 6])
                if c1.button("👍", key=f"up_{i}"):
                    store.add_feedback(st.session_state.cid, i, "up")
                    st.toast("Feedback recorded")
                if c2.button("👎", key=f"neg_{i}"):
                    store.add_feedback(st.session_state.cid, i, "down")
                    _msgs = conv.get("messages", [])
                    _q = next((m.get("content", "") for m in reversed(_msgs[:i])
                               if m.get("role") == "user"), "")
                    try:
                        import datetime as _dt
                        _cand = {"query": _q, "conversation_id": st.session_state.cid,
                                 "message_idx": i, "rating": "down",
                                 "created_at": _dt.datetime.now().isoformat(timespec="seconds")}
                        with open("data/benchmarks/mining_candidates.jsonl", "a", encoding="utf-8") as _fh:
                            _fh.write(json.dumps(_cand, ensure_ascii=False) + "\n")
                        st.toast("Feedback recorded — saved as a mining candidate")
                    except Exception:
                        st.toast("Feedback recorded — add the gold answer to data/benchmarks/")
            else:
                if st.button("✏️ Edit & resend", key=f"edit_{i}"):
                    st.session_state.editing[i] = m["content"]
        if i in st.session_state.editing:
            new = st.text_area("Edit message", st.session_state.editing[i], key=f"ta_{i}")
            if st.button("Resend", key=f"resend_{i}"):
                del st.session_state.editing[i]
                st.session_state.pending = new
                st.rerun()

    prompt = st.chat_input("Ask about AUTOSAR… (release/platform asked back only if missing)")
    pending = st.session_state.pop("pending", None) or prompt
    if pending:
        st.session_state.last_followups = []
        with st.chat_message("user"):
            st.markdown(pending)
        store.add_message(st.session_state.cid, "user", pending)
        adv = st.session_state.get("adv", {})
        known = dict(slots)
        if adv.get("rel"):
            known["releases"] = [adv["rel"]]
        if adv.get("plat"):
            known["platforms"] = [adv["plat"]]
        if adv.get("mod"):
            known["modules"] = [adv["mod"]]
            known["module_confirmed"] = True
        if adv.get("skip"):
            known["skip_clarify"] = True
        spec = _spec_from_session()
        settings.llm_num_predict = st.session_state.get("num_predict", 600)
        depth_k = st.session_state.get("depth", 8)
        import queue as _queue
        import threading as _threading
        import time as _time
        q: _queue.Queue = _queue.Queue()

        def _pump():
            try:
                _hist = [{"role": m["role"], "content": m["content"]}
                         for m in conv.get("messages", [])]
                for _ev in run_staged(_engine(), pending, spec, {}, known,
                                      top_k=depth_k, history=_hist):
                    q.put(_ev)
            except Exception as e:  # never leave the UI spinning silently
                q.put({"event": "status", "stage": "error", "message": str(e)[:300]})
            finally:
                q.put(None)

        _threading.Thread(target=_pump, daemon=True).start()
        t0 = _time.time()
        with st.chat_message("assistant"):
            status = st.status("Working…", expanded=False)
            ph = st.empty()
            acc, final_ev = "", None
            ev_cards: list[dict] = []
            clarify_ev = None
            err_msg = ""
            alive = True
            while alive:
                try:
                    ev = q.get(timeout=0.5)
                except _queue.Empty:
                    el = int(_time.time() - t0)
                    status.update(label=f"answer_drafting: generating… {el}s "
                                        f"(capped at {settings.llm_num_predict} tokens; "
                                        f"⏹ top-right menu stops the run)", state="running")
                    continue
                if ev is None:
                    alive = False
                    break
                kind = ev.get("event")
                if kind == "status":
                    if ev.get("stage") == "error":
                        err_msg = ev.get("message", "")
                    status.update(label=f"{ev.get('stage')}: {ev.get('message')}", state="running")
                elif kind == "clarify":
                    clarify_ev = ev
                    alive = False
                elif kind == "token":
                    acc += ev.get("text", "")
                    ph.markdown(acc + "▌")
                elif kind == "evidence":
                    ev_cards.append(ev)
                elif kind == "complete":
                    final_ev = ev
            status.update(label="Done", state="complete")
            if clarify_ev is not None:
                st.session_state.clarify = clarify_ev
                st.markdown(clarify_ev["question"])
                store.add_message(st.session_state.cid, "assistant", clarify_ev["question"],
                                  {"clarify": clarify_ev.get("missing", [])})
                store.log_query(st.session_state.cid, pending, [], classify_outcome("", clarify=True),
                                latency_s=_time.time() - t0)
                st.rerun()
            full = (final_ev or {}).get("answer", acc)
            if not (full or "").strip():
                # Never persist or render a silent empty answer: say what happened.
                full = ("⚠️ The answer run produced no output"
                        + (f": {err_msg}" if err_msg else
                           " (no answer event arrived — the run may have been stopped).")
                        + " Please retry; if it repeats, check the Trace tab and report the "
                          "last status message.")
            body, src = _split_sources(full)
            ph.empty()
            _render_mermaid_blocks(body)  # chat shows the answer; sources collapse below
            if src.strip():
                with st.expander(f"📚 Sources ({len(_cite_labels(full))})", expanded=False):
                    for line in _compact_sources(src):
                        st.markdown(f"- {line}")
            plan = (final_ev or {}).get("plan", {})
            if plan.get("corrections"):
                st.caption("Interpreted as: " + "; ".join(
                    f"“{a}” → “{b}”" for a, b in
                    [(c.get("from", ""), c.get("to", "")) for c in plan["corrections"]]))
            # persist model with the conversation: each chat keeps its own AI model
            _cur_model = {"provider": st.session_state.get("provider", "ollama"),
                          "ollama_model": st.session_state.get("ollama_model", ""),
                          "cloud_model": st.session_state.get("cloud_model", ""),
                          "cloud_base": st.session_state.get("cloud_base", "")}
            import sqlite3 as _s3
            _merged = store.get_slots(st.session_state.cid)
            _merged.update({k: v for k, v in _cur_model.items() if v})
            _c3 = _s3.connect("data/canonical/chat.db")
            _c3.execute("UPDATE conversations SET slots_json = ? WHERE id = ?",
                        (json.dumps(_merged), st.session_state.cid))
            _c3.commit()
            _c3.close()
            store.add_message(st.session_state.cid, "assistant", full,
                               {"trace": (final_ev or {}).get("trace", {}),
                                "llm": (final_ev or {}).get("llm", ""),
                                "plan": plan,
                                "graph": (final_ev or {}).get("graph", []),
                                "evidence": ev_cards,
                                "followups": (final_ev or {}).get("followups", [])})
            store.log_query(st.session_state.cid, pending,
                            [e.get("source_id", "") for e in ev_cards if e.get("source_id")],
                            classify_outcome(full, citation_coverage=(final_ev or {}).get("citation_coverage")),
                            intent=plan.get("intent", ""),
                            latency_s=_time.time() - t0,
                            llm=(final_ev or {}).get("llm", ""),
                            confidence=(final_ev or {}).get("confidence"))
            st.session_state.last = final_ev or {}
            st.session_state.last_evidence = ev_cards
            st.session_state.last_followups = (final_ev or {}).get("followups", [])
            st.rerun()

    # follow-up suggestions: continue the result or type your own next question
    fups = st.session_state.get("last_followups", [])
    if fups and not st.session_state.get("clarify"):
        st.caption("Continue exploring:")
        fcols = st.columns(len(fups))
        for k, f in enumerate(fups):
            if fcols[k].button(f, key=f"fup_{k}"):
                st.session_state.last_followups = []
                st.session_state.pending = f
                st.rerun()

    _autoscroll()

    # clarification chips (req. 1)
    cl = st.session_state.get("clarify")
    if cl:
        st.info(cl["question"])
        chips = st.columns(4)
        rels = ["4.4.0", "4.3.1", "R22-11", "any release"]
        for k, r in enumerate(rels):
            if chips[k % 4].button(r, key=f"chip_rel_{r}"):
                _apply_clarify(r)
        mods = cl.get("detected_modules", [])
        if mods:
            mcols = st.columns(len(mods) + 1)
            for k, m in enumerate(mods):
                if mcols[k].button(f"✓ {m}", key=f"chip_mod_{m}"):
                    _apply_clarify(m, slot="modules")
            new_mod = mcols[len(mods)].selectbox("Change module",
                ["", "CanIf", "CanDrv", "CanSM", "PduR", "Com", "SOME-IP", "ECUC", "Dcm", "Dem", "DoIP"])
            if new_mod and st.button("Use module", key="chip_mod_use"):
                _apply_clarify(new_mod, slot="modules")
        st.caption("To stop a running generation use Streamlit's ⏹ stop control (top-right running indicator); "
                   "the API/SSE path supports per-request /stop.")


with tab_ws:
    st.subheader("🏢 Workspace chat")
    st.caption("Ask inside one workspace. Only that workspace's documents are searched, "
               "and every answer cites its sources.")
    import sqlite3 as _ws_db
    from src.security.workspaces import authorized_document_ids as _ws_authorized
    _wc = _ws_db.connect(settings.canonical_db)
    try:
        try:
            _ws_rows = _wc.execute("SELECT workspace_id, name FROM workspaces ORDER BY name").fetchall()
        except Exception:
            _ws_rows = []
    finally:
        _wc.close()
    _ws_map = {f"{name} ({wid})": wid for wid, name in _ws_rows} or {
        f"Default ({settings.default_workspace})": settings.default_workspace}
    _ws_id = _ws_map[st.selectbox("Workspace", list(_ws_map), key="ws_chat_ws")]
    _ws_q = st.text_input("Question", key="ws_chat_q",
                          placeholder="Ask a question in this workspace…")
    _ws_skip = st.checkbox("Answer without asking for release/platform", key="ws_chat_skip")
    if st.button("Ask", key="ws_chat_ask", type="primary") and _ws_q.strip():
        _wc = _ws_db.connect(settings.canonical_db)
        try:
            # Local desktop UI has no login: operate as the workspace owner so the
            # same document-authorization helper as the API decides what is visible.
            _ws_allowed = _ws_authorized(_wc, "local-ui", _ws_id, "owner")
        finally:
            _wc.close()
        from src.system.context import workspace_context as _ws_context
        with st.spinner("Retrieving from this workspace…"), _ws_context(_ws_id):
            _ws_events = list(run_staged(_engine(), _ws_q, _spec_from_session(), {},
                                         {"skip_clarify": _ws_skip},
                                         allowed_doc_ids=_ws_allowed))
        st.session_state["ws_chat_last"] = {
            "query": _ws_q,
            "final": next((e for e in reversed(_ws_events) if e.get("event") == "complete"), {}),
            "clarify": next((e for e in _ws_events if e.get("event") == "clarify"), None),
            "evidence": [e for e in _ws_events if e.get("event") == "evidence"],
        }
    _ws_last = st.session_state.get("ws_chat_last")
    if _ws_last:
        st.markdown(f"**Q:** {_ws_last['query']}")
        if _ws_last.get("clarify"):
            st.info(_ws_last["clarify"].get("question", ""))
        _ws_final = _ws_last.get("final") or {}
        if _ws_final.get("answer"):
            _ws_body, _ws_src = _split_sources(_ws_final["answer"])
            _render_mermaid_blocks(_ws_body)
            if _ws_src.strip():
                with st.expander(f"📚 Sources ({len(_cite_labels(_ws_final['answer']))})",
                                 expanded=False):
                    for _ws_line in _compact_sources(_ws_src):
                        st.markdown(f"- {_ws_line}")
            st.caption(f"Confidence {_ws_final.get('confidence', 0):.2f} · "
                       f"{_ws_final.get('level', '?')} · model {_ws_final.get('llm', '?')}")
        _ws_ev = _ws_last.get("evidence") or []
        if _ws_ev:
            st.caption("Evidence")
            for _e in _ws_ev:
                with st.expander(f"{_e.get('label')} · {_e.get('source_pdf', '')} p.{_e.get('page')}",
                                 expanded=False):
                    st.markdown(f"**Section:** {_e.get('section') or '—'}")
                    st.text(_e.get("snippet", ""))


with tab_ev:
    cards = st.session_state.get("last_evidence", [])
    st.caption("Exact retrieved passages for the last answer — each card links to its source page.")
    if not cards:
        st.info("Ask a question in Chat — evidence cards with page previews appear here.")
    for e in cards:
        with st.expander(f"{e.get('label')} · {e.get('source_pdf','')} p.{e.get('page')} · "
                         f"{e.get('release') or '?'} · rel={e.get('relevance', 0):.2f}", expanded=False):
            st.markdown(f"**Section:** {e.get('section') or '—'}  \n"
                        f"**Module:** {e.get('module') or '—'} · **Platform:** {e.get('platform') or '—'}  \n"
                        f"**Requirements:** {', '.join(e.get('requirement_ids', [])) or '—'}")
            st.text(e.get("snippet", ""))
with tab_trace:
    last = st.session_state.get("last", {})
    if last:
        st.json(last.get("trace", {}))
    else:
        st.caption("Safe operational summary (query plan, filters, counts, coverage, confidence) appears here.")
with tab_graph:
    last = st.session_state.get("last", {})
    # Persistent store first (Phase 4): edges for the last answer's evidence with
    # snapshot provenance. Falls back to the run's ephemeral edges on old stores.
    edges = []
    try:
        from src.graph.query import evidence_graph as _graph_edges
        edges = _graph_edges(settings.canonical_db,
                             st.session_state.get("last_evidence", [])) or []
    except Exception:
        edges = []
    if not edges:
        edges = (last.get("graph", []) or [])
    if edges:
        for e in edges[:30]:
            flag = " (inferred)" if e.get("is_inferred") else ""
            st.markdown(f"`{e['subject']} → {e['object']}` *{e['predicate']}*{flag} — {e.get('source_pdf','')} p.{e.get('page')}")
    else:
        st.caption("Module/API relationship edges with source links appear here.")

with tab_src:
    st.subheader("🔗 Project sources — local folder or Git server link")
    st.caption("Link once, chat grounds answers in these files. Scope tags keep OEM / customer / "
               "project files separated.")
    from src.ingestion import project_sources as _ps2
    with st.form("link_source"):
        c1, c2 = st.columns(2)
        sname = c1.text_input("Source name", placeholder="BrakeECU-SWC, VendorCanStack…")
        skind = c2.selectbox("Content", ["mixed", "arxml", "config", "code"])
        c3, c4 = st.columns(2)
        local_dir = c3.text_input("Local PC folder or file", placeholder=r"C:\work\ecu\swc  (or \\server\share\ecu)")
        git_url = c4.text_input("Server Git link", placeholder="https://git.company.com/ecu/swc.git")
        go = st.form_submit_button("Link + index source")
    if go:
        loc = git_url.strip() or local_dir.strip()
        if not sname or not loc:
            st.error("Give the source a name AND a local folder/file or a Git link.")
        else:
            try:
                with st.spinner("Linking + indexing (Git clone on first link, incremental after)…"):
                    rec = _ps2.register_source(
                        sname, loc, kind=skind,
                        scope_type=st.session_state.get("scope_type", "project"),
                        scope_name=st.session_state.get("scope_name", "default"),
                        tenant_id=st.session_state.get("tenant_id", "default"),
                        project_id=st.session_state.get("project_id", "default"))
                    res = _ps2.ingest_source(rec["source_id"], settings.canonical_db)
                    chunks = load_chunks(settings.canonical_db)
                    idx = HybridIndex()
                    idx.build(chunks)
                    idx.save("data/indexes/hybrid", fingerprint=db_fingerprint(settings.canonical_db))
                    _engine.clear()
                st.success(f"Linked **{sname}** [{rec['scope_type']}:{rec['scope_name']}] — "
                           f"{res['files']} files → {res['chunks']} chunks. Ask about it in Chat.")
            except Exception as e:
                st.error(f"Link failed: {e}")
    st.divider()
    st.subheader("Linked sources")
    for r in _ps2.load_registry():
        cols = st.columns([4, 3, 1])
        cols[0].markdown(f"**{r['name']}** `[{r['scope_type']}:{r['scope_name']}]` "
                         f"({r.get('kind')}) — {r.get('files_indexed', 0)} files / "
                         f"{r.get('chunks_indexed', 0)} chunks")
        cols[1].caption(r.get("local_path", r.get("location", ""))[:80])
        if cols[2].button("Re-index", key=f"reidx_{r['source_id']}"):
            try:
                with st.spinner("Re-indexing…"):
                    res = _ps2.ingest_source(r["source_id"], settings.canonical_db)
                    chunks = load_chunks(settings.canonical_db)
                    idx = HybridIndex()
                    idx.build(chunks)
                    idx.save("data/indexes/hybrid", fingerprint=db_fingerprint(settings.canonical_db))
                    _engine.clear()
                st.success(f"Re-indexed: {res['chunks']} chunks.")
            except Exception as e:
                st.error(f"Re-index failed: {e}")

with tab_arxml:
    st.subheader("⚙ ARXML & code evidence actually indexed")
    st.caption("Deterministic parse first — chat explains from this, never from prose guesses.")
    from src.ingestion import project_sources as _ps3
    rows = _ps3.load_registry()
    arxml_rows = [r for r in rows if r.get("kind") in ("arxml", "mixed")]
    if not arxml_rows:
        st.info("No ARXML/config/code sources linked yet — use Project Sources or the sidebar uploader.")
    for r in arxml_rows:
        with st.expander(f"{r['name']} [{r['scope_type']}:{r['scope_name']}]", expanded=False):
            st.caption(r.get("local_path", ""))
            try:
                from src.ingestion.arxml.parser import parse_arxml as _parse
                shown = 0
                for root, _d, files in os.walk(r["local_path"] if os.path.isdir(r["local_path"]) else "."):
                    for fn in sorted(files):
                        if not fn.lower().endswith((".arxml", ".xml")) or shown >= 3:
                            continue
                        fp = os.path.join(root, fn)
                        try:
                            with open(fp, encoding="utf-8", errors="replace") as f:
                                topo = _parse(f.read(300_000), artifact_id=fn).get("topology", {})
                            swcs = [s.get("name") for s in topo.get("software_components", [])[:15]]
                            st.markdown(f"`{fn}` — SWCs: {', '.join(swcs) or '—'} · "
                                        f"connectors: {len(topo.get('connectors', []))} · "
                                        f"unresolved: {len(topo.get('unresolved_refs', []))}")
                            shown += 1
                        except Exception as e:
                            st.caption(f"{fn}: parse note — {e}")
                    if shown:
                        break
            except Exception as e:
                st.caption(f"Topology preview unavailable: {e}")

with tab_tokens:
    st.subheader("🎚 Token caps — edit without touching code")
    st.caption("Stored in `config/generation.yaml`. Sidebar presets (Concise/Standard/Detailed) read these values.")
    import os as _os2
    cfg_path = _os2.path.join(str(ROOT), "config", "generation.yaml")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        raw = ""
    edited = st.text_area("config/generation.yaml", raw, height=300, key="tok_cfg")
    c1, c2 = st.columns(2)
    if c1.button("Save token config"):
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write(edited)
            from src.config import settings as _smod
            _smod.TOKEN_CAPS.update(_smod._load_token_caps())
            st.success("Saved. New chat turns use the updated caps (sidebar shows the numbers).")
        except Exception as e:
            st.error(f"Save failed: {e}")
    if c2.button("Reload defaults into editor"):
        st.session_state.tok_cfg = raw
        st.rerun()
