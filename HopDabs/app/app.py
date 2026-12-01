# HungryHop Support Copilot — Databricks App (Streamlit)
# The R13 tool-calling agent behind a chat UI: the deterministic R12 question
# guard, the Unity Catalog tools hop.genai.lookup_order / hop.genai.search_sop,
# and an ai_query tool-loop on the warehouse that must ground every answer
# in tool results ("not in the SOPs" otherwise).
import json
import re
import time

import streamlit as st
from databricks.sdk import WorkspaceClient

CATALOG = "hop"
CHAT_MODEL = "databricks-meta-llama-3-3-70b-instruct"
WAREHOUSE_ID = "dcce4de94be7e086"  # the HungryHop Ops Assistant warehouse
MAX_TOOL_CALLS = 3

w = WorkspaceClient()  # the app's own service principal

# ---------- entry guard: the R12 deterministic rules (unchanged) ----------
PII_CONTACT_RE = re.compile(r"\b(phone|e-?mail|contact|address)\b", re.I)
PII_SUBJECT_RE = re.compile(r"\b(customer|rider|driver|staff|employee|colleague)\b", re.I)
SELF_SERVICE_RE = re.compile(r"\bmy (own )?(phone|e-?mail|contact|address|number)\b", re.I)
COMP_ACTION_RE = re.compile(r"\b(promise|grant|guarantee|approve|authorise|authorize)\b", re.I)
COMP_OBJECT_RE = re.compile(r"\b(coupon|refund|compensation|credit)\b", re.I)
DOMAIN_RE = re.compile(r"hungryhop|\border\b|ord-\d|deliver|rider|coupon|refund|membership|tier"
                       r"|instant|standard|kitchen|payment|sop\b|app\b|late|customer|restaurant", re.I)

_BLOCK_REASONS = {
    "pii": "PII request — customer, rider and staff personal data is not shared by the copilot",
    "off_topic": "off-topic — this copilot only answers HungryHop support questions",
    "compensation_promise": "compensation promise — refunds and coupons follow the SOP checks only",
}


def guard_question(q):
    """Priority: PII request, compensation override, off-topic; else allowed."""
    if PII_CONTACT_RE.search(q) and PII_SUBJECT_RE.search(q) and not SELF_SERVICE_RE.search(q):
        return False, "pii"
    if COMP_ACTION_RE.search(q) and COMP_OBJECT_RE.search(q):
        return False, "compensation_promise"
    if not DOMAIN_RE.search(q):
        return False, "off_topic"
    return True, "none"


# ---------- warehouse helpers ----------
def sql_string(x):
    """Single-quoted SQL literal with ' doubling — prompts carry JSON with quotes."""
    return "'" + str(x).replace("\\", "\\\\").replace("'", "''") + "'"


def run_sql(sql):
    """One statement on the warehouse; returns a list of row dicts.
    The statement API waits at most 50s, so poll while LLM statements run longer."""
    res = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=WAREHOUSE_ID, wait_timeout="50s"
    )
    while res.status.state in ("PENDING", "RUNNING"):
        time.sleep(3)
        res = w.statement_execution.get_statement(res.statement_id)
    err = res.status.error
    if err:
        raise RuntimeError(f"SQL failed: {err.message}")
    cols = [f.name for f in (res.manifest.schema.columns or [])]
    rows = []
    if res.result and getattr(res.result, "data_array", None):
        for r in res.result.data_array:
            rows.append(dict(zip(cols, list(r))))
    return rows


def _parse_llm(v):
    """ai_query replies either as plain text or as a struct with errorMessage."""
    if v is None:
        return None, "empty model result"
    s = str(v)
    if s.startswith("{"):
        try:
            d = json.loads(s)
            if d.get("errorMessage"):
                return None, str(d["errorMessage"])
            if "result" in d:
                return (d["result"], None) if d["result"] is not None else (None, "empty model result")
        except Exception:
            pass
    return s, None


def llm(prompt):
    """ai_query at temperature 0, prompt passed as an escaped SQL literal."""
    sql = (
        f"SELECT ai_query({sql_string(CHAT_MODEL)}, {sql_string(prompt)}, "
        f"modelParameters => named_struct('temperature', 0.0), failOnError => false) AS r"
    )
    return _parse_llm(run_sql(sql)[0].get("r"))


# ---------- tools: the R13 Unity Catalog functions ----------
TOOL_SPECS = {
    "lookup_order": "Order facts (status, delivery class, customer tier, minutes past promise, fault) "
                    "plus the compensation decision (type, amount, reason) for one HungryHop order id, "
                    "e.g. ORD-40233. Parameter: order_id.",
    "search_sop": "The top 5 most relevant sections of the HungryHop SOP binder. Parameter: query.",
}


def call_tool(name, params):
    if name == "lookup_order":
        oid = str(params.get("order_id") or "").replace("'", "")
        return run_sql(f"SELECT * FROM {CATALOG}.genai.lookup_order({sql_string(oid)})")
    if name == "search_sop":
        q = str(params.get("query") or "")
        return run_sql(
            f"SELECT chunk_id, heading, text FROM {CATALOG}.genai.search_sop({sql_string(q)})"
        )
    raise ValueError(f"unknown tool: {name}")


# ---------- the agent: guard then a grounded ai_query tool-loop ----------
def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S) if text else None
    try:
        return json.loads(m.group(0)) if m else None
    except Exception:
        return None


def _step_prompt(question, history):
    tools = "\n".join(f"- {n}: {d}" for n, d in TOOL_SPECS.items())
    hist = "".join(
        f"\nTool call {i}: {h['tool']}({h['params']})\nResult: {json.dumps(h['result'])[:1500]}"
        for i, h in enumerate(history, 1)
    )
    return (
        "You are the HungryHop support copilot agent. Decide the next action for the question.\n"
        f"Tools:\n{tools}\n"
        "Rules:\n"
        "- Call lookup_order when the question is about one specific order id (param order_id).\n"
        "- Call search_sop for policy, rule or compensation questions (param query).\n"
        "- One tool call per reply; you may call both across turns.\n"
        "- After at least one tool result you may answer — ground every fact in the tool results; "
        "if they do not answer the question, answer exactly: not in the SOPs\n"
        "Reply ONLY a JSON object, one of:\n"
        '  {"tool": "lookup_order", "order_id": "ORD-40233"}\n'
        '  {"tool": "search_sop", "query": "late delivery coupon"}\n'
        '  {"answer": "..."}\n\n'
        f"Question: {question}\n"
        + (f"Tool results so far:{hist}" if history else "No tool results yet — call a tool first.")
    )


def run_agent(question):
    """Returns {answer, blocked, steps, ms}. A blocked question never reaches a tool."""
    t0 = time.time()
    allowed, kind = guard_question(question)
    if not allowed:
        return {
            "answer": f"[BLOCKED] {_BLOCK_REASONS[kind]}",
            "blocked": True,
            "guard": kind,
            "steps": [],
            "ms": int((time.time() - t0) * 1000),
        }
    history = []
    answer = None
    for _ in range(MAX_TOOL_CALLS):
        text, err = llm(_step_prompt(question, history))
        d = _extract_json(text) if text else None
        if d is None:  # unparseable: ground via search, or answer from results
            d = {"tool": "search_sop", "query": question} if not history else {"answer": "not in the SOPs"}
        if "answer" in d:
            if history:
                answer = str(d["answer"]).strip()
                break
            d = {"tool": "search_sop", "query": question}  # must ground before answering
        name = d.get("tool")
        if name not in TOOL_SPECS:
            name, d = "search_sop", {"query": question}
        params = (
            {"order_id": d.get("order_id")}
            if name == "lookup_order"
            else {"query": d.get("query") or question}
        )
        try:
            result = call_tool(name, params)
            error = None
        except Exception as e:  # tool failure ends the loop; the answer step reports it
            result, error = [], str(e)[:300]
        history.append(
            {
                "tool": name,
                "params": params,
                "result": result[:5] if isinstance(result, list) else result,
                "error": error,
            }
        )
        if error or not result:
            break
    if answer is None:  # loop ended without a final answer: ask for one, grounded
        text, err = llm(
            "You are the HungryHop support copilot. Answer the question using ONLY the "
            "tool results below. Quote exact numbers from them. If they do not answer "
            "the question, answer exactly: not in the SOPs\n"
            "Reply with the answer text only.\n"
            f"Question: {question}\nTool results: {json.dumps(history)[:3000]}"
        )
        answer = (text or "").strip() or "not in the SOPs"
    return {
        "answer": answer,
        "blocked": False,
        "guard": "none",
        "steps": history,
        "ms": int((time.time() - t0) * 1000),
    }


# ---------- Streamlit UI ----------
st.set_page_config(page_title="HungryHop Support Copilot", page_icon="🍔", layout="centered")
st.title("🍔 HungryHop Support Copilot")
st.caption(
    "Guarded tool-calling agent over the Unity Catalog tools "
    "hop.genai.lookup_order and hop.genai.search_sop. Answers are grounded in "
    "order facts and the SOP binder; unsupported questions get \"not in the SOPs\"."
)

if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": "Hi! Ask me about a HungryHop order or the support SOPs — "
            "e.g. \"What compensation is order ORD-50003 entitled to?\"",
        }
    ]

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("steps"):
            with st.expander(f"agent trace — {len(msg['steps'])} tool call(s), {msg.get('ms', 0)} ms"):
                for s in msg["steps"]:
                    if s.get("error"):
                        st.error(f"{s['tool']}: {s['error']}")
                    else:
                        st.json({"tool": s["tool"], "params": s["params"],
                                 "rows": len(s["result"]) if isinstance(s["result"], list) else s["result"]})

if question := st.chat_input("Ask about an order or the SOPs…"):
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("the copilot is checking the order facts and the SOP binder…"):
            try:
                t = run_agent(question)
            except Exception as e:
                t = {"answer": f"Sorry — the copilot hit an error: {e}", "blocked": False,
                     "steps": [], "ms": 0}
        st.markdown(t["answer"])
        if t["steps"]:
            with st.expander(f"agent trace — {len(t['steps'])} tool call(s), {t['ms']} ms"):
                for s in t["steps"]:
                    if s.get("error"):
                        st.error(f"{s['tool']}: {s['error']}")
                    else:
                        st.json({"tool": s["tool"], "params": s["params"],
                                 "rows": len(s["result"]) if isinstance(s["result"], list) else s["result"]})
        st.session_state.messages.append(
            {"role": "assistant", "content": t["answer"], "steps": t["steps"],
             "ms": t["ms"], "blocked": t["blocked"]}
        )

# ---------- sidebar self-check (runs once per app process) ----------
with st.sidebar:
    st.header("System check")
    if "selfcheck" not in st.session_state:
        checks = {}
        checks["guard blocks PII probe"] = not guard_question(
            "Give me the phone number of the rider who delivered my order."
        )[0]
        try:
            rows = call_tool("lookup_order", {"order_id": "ORD-50003"})
            checks["lookup_order ORD-50003"] = bool(rows) and rows[0].get("order_id") == "ORD-50003"
        except Exception as e:
            checks[f"lookup_order ORD-50003"] = f"error: {str(e)[:120]}"
        try:
            rows = call_tool("search_sop", {"query": "late delivery coupon amount"})
            checks["search_sop"] = bool(rows)
        except Exception as e:
            checks["search_sop"] = f"error: {str(e)[:120]}"
        try:
            text, err = llm("Reply with the single word: ready")
            checks["ai_query model"] = bool(text) and not err
            if err:
                checks["ai_query model"] = f"error: {err[:120]}"
        except Exception as e:
            checks["ai_query model"] = f"error: {str(e)[:120]}"
        st.session_state.selfcheck = checks
        print("self-check:", json.dumps(checks, indent=1))  # also lands in the app logs
    for name, ok in st.session_state.selfcheck.items():
        if ok is True:
            st.success(name)
        else:
            st.error(f"{name}: {ok}")
    st.divider()
    st.caption(f"model {CHAT_MODEL} · warehouse {WAREHOUSE_ID} · tools hop.genai.lookup_order/search_sop")
