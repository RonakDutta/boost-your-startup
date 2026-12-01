"""
Failure Simulator: finds the places where a startup's code is likely to fail,
shows how far each failure would spread, and uses research papers to pick the
solution for each kind of failure.

Steps (each one is a trace step, so the UI shows real progress):
1. Failure Scanner   (code)       : fixed AST checks, each mapped to a CWE weakness type.
2. Failure Spread    (code)       : call graph, who calls the failing function and which entry points it reaches,
                                    plus a short "what happens if it fails" scenario built from those facts.
3. Solution Research (live search): every failure kind has 2-3 known solutions (tools/failure_solutions.py);
                                    papers are searched for each solution on arXiv, Semantic Scholar and OpenAlex,
                                    and a paper counts for a solution only if it names that technique.
4. Solution Ranking  (code)       : each option gets a score from three parameters (research support, paper
                                    match, work needed); the highest score is chosen.
5. Fix Writer        (1 AI call)  : code for the chosen solution at the most serious failure point of each kind,
                                    with the settings it uses and a short reason citing the papers.
6. Fix Critic        (code)       : each fix must parse, the same check must no longer fire on it, its settings
                                    must appear in the code, and every [R] citation must point to a retrieved paper.
The readiness score is computed in code from the findings.
"""

import json
import logging
import os
import re
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from agents.prior_art_agent import clean_citations, embed_texts, support_ratio
from agents.workflow_state import AgentWorkflowState
from core.config import settings
from core.llm import AGENT_MAX_TOKENS, llm_client
from tools import failure_checks as checks
from tools import failure_solutions as solutions
from tools.paper_search import ieee_reference, search_papers

logger = logging.getLogger(__name__)

MAX_FINDINGS = 40          # shown in the report
MAX_RESEARCH_TYPES = 5     # failure kinds that get solutions
PAPERS_PER_OPTION = 3
MAX_FIXES = 5              # failure points sent to the Fix Writer (one per kind)
CONTEXT_MAX_LINES = 30
ABSTRACT_CHARS = 450

FIX_PROMPT = """You help a student startup fix failure points that a code scanner found.
For each failure point you get: its id, the kind of failure, the CWE weakness id, the code (with line numbers), the solution that was chosen for it from research, and up to 3 research papers [R1], [R2], [R3] that back that solution (title and part of the abstract).

Return JSON only:
{"fixes": [{"id": "F1", "what_can_go_wrong": "1 or 2 short sentences about what fails for the users", "fixed_code": "the corrected code, same lines, plain Python without line numbers", "why_it_works": "1 or 2 sentences on why this solution stops the failure, citing the papers like [R1]", "settings": [{"name": "timeout", "value": "5", "why": "a few words"}]}]}
Rules:
- Apply the chosen solution, not a different one.
- fixed_code must be valid Python and must remove the failure point. Keep it short; change only what is needed.
- settings: the values your fixed_code uses for this solution (time limits, retry counts, sizes), at most 3. Write each value exactly as it appears in fixed_code. Use an empty list if the solution has no such values.
- why_it_works may only use facts from the given abstracts. If no paper is given, explain it in plain words without citations.
- No markdown, no extra keys."""


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if len(s.strip()) > 30]


def key_sentence(abstract: str, topic: str) -> str:
    """The abstract sentence that shares the most words with the failure topic (no AI)."""
    best, best_score = "", -1.0
    for sentence in _sentences(abstract)[:12]:
        score = support_ratio(topic, sentence)
        if score > best_score:
            best, best_score = sentence, score
    return best[:300]


class FailureSimulatorAgent:
    def __init__(self, searcher=search_papers):
        self.llm = llm_client
        self.searcher = searcher
        self.research_enabled: Optional[bool] = None  # None: follow PRIOR_ART_ENABLED (tests set it)

    # ------------------------------------------------------------ 1. scan

    @staticmethod
    def scan(index, repo_path: str) -> Tuple[List[checks.Finding], int, Dict[str, int]]:
        findings: List[checks.Finding] = []
        scanned = 0
        skipped_tests = 0
        for rel in index.file_list:
            if checks.is_test_file(rel):
                skipped_tests += 1
                continue
            path = os.path.join(repo_path, rel)
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    source = handle.read()
            except OSError:
                continue
            scanned += 1
            lines = source.splitlines()
            hits = checks.scan_source(source, rel)
            secrets = [extra for kind, _, extra in hits if kind == "hardcoded_secret"]
            chunks = [c for c in index.get_file_chunks(rel) if c.chunk_type == "function"]
            for kind, line, extra in hits:
                owner = None
                for chunk in chunks:  # innermost function that holds the line
                    if chunk.start_line <= line <= chunk.end_line and (owner is None or chunk.start_line >= owner.start_line):
                        owner = chunk
                if owner and owner.end_line - owner.start_line < CONTEXT_MAX_LINES:
                    start, end = owner.start_line, owner.end_line
                else:
                    start, end = max(1, line - 4), min(len(lines), line + 4)
                context = "\n".join(lines[start - 1:end])
                code_line = lines[line - 1] if 0 < line <= len(lines) else ""
                for secret in secrets:
                    context, code_line = checks.mask_secret(context, secret), checks.mask_secret(code_line, secret)
                findings.append(checks.Finding(
                    id="", type=kind, file_path=rel, line=line, symbol=owner.name if owner else "",
                    code_line=code_line.strip(), context_start=start, context_code=context,
                ))
        rank = {"high": 0, "medium": 1, "low": 2}
        findings.sort(key=lambda f: (rank[checks.FAILURE_TYPES[f.type]["severity"]], f.file_path, f.line))
        for n, f in enumerate(findings, start=1):
            f.id = f"F{n}"
        return findings, scanned, {"test_files_skipped": skipped_tests}

    # ------------------------------------------------------------ 2. spread

    @staticmethod
    def spread(index, findings: List[checks.Finding]) -> None:
        """Who is hit when this code fails: callers from the call graph, and a scenario built from them."""
        from agents.change_impact_agent import ChangeImpactAgent

        impact_agent = ChangeImpactAgent(codebase_index=index)
        cache: Dict[Tuple[str, str], Any] = {}
        for f in findings:
            target = f.symbol.split(".")[-1]
            callers: List[Dict[str, Any]] = []
            entries: List[str] = []
            if target:
                key = (target, f.file_path)
                if key not in cache:
                    try:
                        cache[key] = impact_agent.analyze_impact(target_symbol=target, target_file=f.file_path).to_dict()
                    except Exception as err:  # pragma: no cover
                        logger.debug(f"[Failure] impact skipped for {target}: {err}")
                        cache[key] = {}
                impact = cache[key]
                for c in (impact.get("direct_callers") or []) + (impact.get("indirect_callers") or []):
                    if not c.get("is_test"):
                        callers.append({"symbol": c["symbol_name"], "file": c["file_path"], "line": c["line"], "depth": c["depth"]})
                entries = [e for e in impact.get("affected_entrypoints") or [] if e]
                if impact_agent._is_entrypoint(f.file_path, target) and target not in " ".join(entries):
                    entries.insert(0, f"{f.file_path}:{target}")
            f.callers = callers[:8]
            f.entrypoints = entries[:5]
            entry_name = (entries[0].split(":")[-1] if entries else (callers[-1]["symbol"] if callers else "")) or ""
            symbol = f"{f.symbol}()" if f.symbol else f"this line in {f.file_path}"
            entry = f"{entry_name}()" if entry_name and entry_name != f.symbol else "the feature that uses it"
            f.scenario = checks.FAILURE_TYPES[f.type]["scenario"].format(symbol=symbol, entry=entry, file=f.file_path)

    # ------------------------------------------------------------ 3. solution research

    def research(self, types: List[str]) -> Tuple[List[Dict[str, Any]], List[str], str]:
        """Live paper search for every known solution of each failure kind.

        Returns (groups, notes, backend label). A group holds the options of one failure kind,
        each with the papers that back it, but no ranking yet (that is step 4).
        """
        notes: List[str] = []
        enabled = settings.prior_art_enabled if self.research_enabled is None else self.research_enabled

        def empty_group(kind: str, searched: bool) -> Dict[str, Any]:
            return {"type": kind, "title": checks.FAILURE_TYPES[kind]["title"], "queries": solutions.queries(kind),
                    "searched": searched, "papers": [], "relevant": 0, "dropped": 0,
                    "options": [{**self._option_view(o), "paper_ids": [], "sims": {}} for o in solutions.options(kind)]}

        if not enabled:
            return [empty_group(k, False) for k in types], ["Paper search is switched off (PRIOR_ART_ENABLED=0)."], "off"

        def one(kind: str):
            try:
                return kind, self.searcher(solutions.queries(kind), per_source=5)
            except Exception as err:
                return kind, err

        groups: List[Dict[str, Any]] = []
        sources: set = set()
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="failure-papers") as pool:
            results = list(pool.map(one, types))
        similarity_backend = ""
        for kind, result in results:
            info = checks.FAILURE_TYPES[kind]
            group = empty_group(kind, True)
            groups.append(group)
            if isinstance(result, Exception):
                notes.append(f"Paper search for '{info['title']}' failed ({str(result)[:80]}).")
                group["searched"] = False
                continue
            sources.update(result.sources_ok)
            if result.from_cache:
                notes.append(f"Papers for '{info['title']}' came from the 7-day cache of an earlier live search.")
            titled = [p for p in result.papers if p.title]
            backing: List[Tuple[Any, List[int]]] = []
            for p in titled:
                text = f"{p.title} {p.abstract}"
                named = checks.mentions_topic(text, kind)
                which = [i for i, o in enumerate(solutions.options(kind)) if solutions.backs(text, o, named)]
                if which:
                    backing.append((p, which))
            group["relevant"], group["dropped"] = len(backing), len(titled) - len(backing)
            if not backing:
                notes.append(f"No paper that names a solution for '{info['title'].lower()}' was found; nothing was invented in its place.")
                continue
            topics = [f"{o['name']}: {o['how']} Fixes {info['title'].lower()}. {o['query']}" for o in solutions.options(kind)]
            vectors, similarity_backend = embed_texts(topics + [f"{p.title}. {p.abstract[:1500]}" for p, _ in backing])
            sims = vectors[len(topics):] @ vectors[:len(topics)].T  # paper x option
            for n, (p, which) in enumerate(backing):
                group["papers"].append({
                    "title": p.title, "authors": p.authors[:4], "year": p.year, "venue": p.venue,
                    "url": p.url, "pdf_url": p.pdf_url, "doi": p.doi, "source": p.source,
                    "citation_count": p.citation_count, "abstract": p.abstract[:900], "_paper": p,
                })
                for i in which:
                    group["options"][i]["paper_ids"].append(n)
                    group["options"][i]["sims"][n] = round(float(sims[n, i]), 3)
        if similarity_backend == "TF-IDF":
            notes.append("Papers were compared with TF-IDF word overlap (the MiniLM model was not available).")
        names = {"arxiv": "arXiv", "semantic_scholar": "Semantic Scholar", "openalex": "OpenAlex"}
        return groups, notes, " + ".join(names.get(x, x) for x in sorted(sources)) or "unavailable"

    @staticmethod
    def _option_view(o: Dict[str, Any]) -> Dict[str, Any]:
        return {"key": o["key"], "name": o["name"], "how": o["how"], "work": o["work"], "query": o["query"]}

    # ------------------------------------------------------------ 4. solution ranking

    @staticmethod
    def rank(group: Dict[str, Any]) -> Dict[str, Any]:
        """Scores every option with the three parameters and picks one (no AI). Numbers the papers R1.. in order."""
        info = checks.FAILURE_TYPES[group["type"]]
        options = group["options"]
        for o in options:
            o["paper_ids"] = sorted(o["paper_ids"], key=lambda n: -o["sims"][n])[:PAPERS_PER_OPTION]
            o["match"] = max((o["sims"][n] for n in o["paper_ids"]), default=0.0)
        best_match = max((o["match"] for o in options), default=0.0)
        work_rank = {"small": 0, "medium": 1, "large": 2}
        for o in options:
            scored = solutions.score(len(o["paper_ids"]), o["match"], best_match, o["work"])
            o["score"], o["parts"], o["paper_count"] = scored["score"], scored["parts"], len(o["paper_ids"])
            o["match_vs_best"] = round(o["match"] / best_match, 2) if best_match > 0 else 0.0
        order = sorted(range(len(options)), key=lambda i: (-options[i]["score"], work_rank[options[i]["work"]], i))
        chosen = options[order[0]] if options else None
        for o in options:
            o["chosen"] = o is chosen

        # Papers: the chosen option's first, then the others' (each paper once), numbered R1, R2, ...
        numbering: Dict[int, str] = {}
        for i in order:
            for n in options[i]["paper_ids"]:
                numbering.setdefault(n, f"R{len(numbering) + 1}")
        papers = []
        for n, ref in numbering.items():
            raw = group["papers"][n]
            p = raw.pop("_paper", None)
            owner = next(o for o in (options[i] for i in order) if n in o["paper_ids"])
            papers.append({**raw, "ref": ref, "similarity": owner["sims"][n],
                           "key_sentence": key_sentence(raw["abstract"], f"{owner['name']} {owner['how']} {owner['query']}"),
                           "ieee": ieee_reference(p, int(ref[1:])) if p else "",
                           "backs": [o["key"] for o in options if n in o["paper_ids"]]})
        for raw in group["papers"]:
            raw.pop("_paper", None)
        for o in options:
            o["refs"] = [numbering[n] for n in o["paper_ids"]]
            o.pop("paper_ids", None)
            o.pop("sims", None)

        if not chosen:
            reason = ""
        elif not group.get("searched"):
            reason = "No paper search ran, so every option has 0 research points; the one with the least work was chosen."
        elif not any(o["paper_count"] for o in options):
            reason = "No paper backed any option, so the one with the least work was chosen."
        else:
            runner = options[order[1]] if len(order) > 1 else None
            reason = (f"Highest score: {chosen['score']} of 100"
                      + (f", ahead of \"{runner['name']}\" ({runner['score']})." if runner else "."))
        return {"type": group["type"], "title": info["title"], "cwe": info["cwe"], "cwe_name": info["cwe_name"],
                "severity": info["severity"], "queries": group["queries"], "searched": group.get("searched", False),
                "relevant": group["relevant"], "dropped": group["dropped"], "options": options,
                "chosen": chosen["key"] if chosen else "", "choice_reason": reason, "papers": papers}

    # ------------------------------------------------------------ 5 + 6. fixes

    @staticmethod
    def pick_for_fixes(findings: List[checks.Finding], kinds: List[str]) -> List[checks.Finding]:
        """The most serious failure point of each kind that got a solution."""
        picked, seen = [], set()
        for f in findings:
            if f.type in kinds and f.type not in seen:
                picked.append(f)
                seen.add(f.type)
        return picked[:MAX_FIXES]

    def advise(self, picked: List[checks.Finding], ranked: Dict[str, Dict[str, Any]]):
        """One AI call for every picked failure point. Returns (fixes by id, source, reason)."""
        if not picked:
            return {}, "deterministic", ""
        blocks = []
        for f in picked:
            info = checks.FAILURE_TYPES[f.type]
            sol = ranked[f.type]
            chosen = next(o for o in sol["options"] if o["chosen"])
            numbered = "\n".join(f"{f.context_start + i:>4} | {line}" for i, line in enumerate(f.context_code.splitlines()))
            mine = [p for p in sol["papers"] if p["ref"] in chosen["refs"]]
            refs = "\n".join(f"[{p['ref']}] {p['title']} ({p['year'] or 'n.d.'}): {p['abstract'][:ABSTRACT_CHARS]}" for p in mine)
            blocks.append(f"### {f.id}: {info['title']} ({info['cwe']} {info['cwe_name']}) in {f.file_path}, line {f.line}\n"
                          f"```\n{numbered}\n```\nChosen solution: {chosen['name']}. {chosen['how']}\n"
                          f"Papers:\n{refs or '(none found)'}")
        try:
            raw = self.llm.generate_json(
                [{"role": "system", "content": FIX_PROMPT}, {"role": "user", "content": "\n\n".join(blocks)}],
                temperature=0.2, max_tokens=AGENT_MAX_TOKENS["failure_fix"],
            )
        except Exception as err:
            return {}, "fallback", str(err)[:200]
        fixes = {}
        for item in raw.get("fixes") or []:
            if isinstance(item, dict) and str(item.get("id", "")).strip() in {f.id for f in picked}:
                fixes[str(item["id"]).strip()] = item
        if not fixes:
            return {}, "fallback", "The fix answer held no usable fixes."
        return fixes, "llm", ""

    @staticmethod
    def _settings(raw: Any) -> List[Dict[str, str]]:
        out = []
        for s in (raw if isinstance(raw, list) else [])[:3]:
            if isinstance(s, dict) and str(s.get("name", "")).strip() and str(s.get("value", "")).strip():
                out.append({"name": str(s["name"]).strip()[:40], "value": str(s["value"]).strip()[:40],
                            "why": str(s.get("why", "")).strip()[:120]})
        return out

    @classmethod
    def critic(cls, f: checks.Finding, item: Optional[Dict[str, Any]], sol: Dict[str, Any]) -> Dict[str, Any]:
        """Checks one fix in code. A fix that fails a check is shown with that result, not hidden."""
        info = checks.FAILURE_TYPES[f.type]
        chosen = next(o for o in sol["options"] if o["chosen"])
        catalogue = next(o for o in solutions.options(f.type) if o["key"] == chosen["key"])
        papers = [p for p in sol["papers"] if p["ref"] in chosen["refs"]]
        if not item:
            note = ""
            if papers:
                top = papers[0]
                note = f"From the abstract of \"{top['title']}\" ({top['year'] or 'n.d.'}): {top['key_sentence']}"
            return {"id": f.id, "type": f.type, "solution": chosen["key"], "what_can_go_wrong": info["why"],
                    "fixed_code": "", "fix_hint": chosen["how"], "why_it_works": note,
                    "cited_refs": [p["ref"] for p in papers[:1]] if note else [],
                    "settings": [{**s, "source": "starting value"} for s in catalogue.get("settings", [])],
                    "generated_by": "fallback",
                    "checks": {"compiles": None, "failure_gone": None, "settings_in_code": None,
                               "citations_valid": True, "abstract_support": None}}
        code = textwrap.dedent(str(item.get("fixed_code") or "")).strip("\n")
        code = re.sub(r"^\s*\d+\s*\|\s?", "", code, flags=re.MULTILINE) if re.match(r"^\s*\d+\s*\|", code) else code
        code_checks = checks.fixed_code_check(code, f.type)
        # The AI may only cite the papers that back the chosen solution; they are renumbered [1..n] in its prompt order.
        local = {p["ref"]: n for n, p in enumerate(papers, start=1)}
        note_raw = re.sub(r"\[R(\d+)\]", lambda m: f"[{local.get('R' + m.group(1), 99)}]", str(item.get("why_it_works") or "").strip())
        note, removed, cited = clean_citations(note_raw, len(papers))
        note = re.sub(r"\[(\d+)\]", lambda m: f"[{papers[int(m.group(1)) - 1]['ref']}]", note)
        cited_papers = [papers[n - 1] for n in cited]
        support = round(sum(support_ratio(note, p["abstract"]) for p in cited_papers) / len(cited_papers), 2) if cited_papers else None
        found = cls._settings(item.get("settings"))
        for s in found:
            s["source"] = "AI"
            s["in_code"] = bool(re.search(r"(?<![\w.])" + re.escape(s["value"]) + r"(?![\w])", code))
        return {"id": f.id, "type": f.type, "solution": chosen["key"],
                "what_can_go_wrong": str(item.get("what_can_go_wrong") or info["why"])[:400],
                "fixed_code": code[:3000], "fix_hint": chosen["how"], "why_it_works": note[:600],
                "cited_refs": [papers[n - 1]["ref"] for n in cited], "settings": found, "generated_by": "llm",
                "checks": {**code_checks, "settings_in_code": all(s["in_code"] for s in found) if found else None,
                           "citations_valid": removed == 0, "abstract_support": support, "citations_removed": removed}}

    # ------------------------------------------------------------ pipeline

    def run(self, index, repo_path: str, state: AgentWorkflowState, step) -> Dict[str, Any]:
        """`step(name, fn)` is the orchestrator's guarded step runner (cancel + crash fallback)."""
        started = time.time()
        findings, scanned, scan_notes = step("Failure Scanner", lambda: self.scan(index, repo_path))
        by_type: Dict[str, int] = {}
        for f in findings:
            by_type[f.type] = by_type.get(f.type, 0) + 1
        state.add_trace(
            "Failure Scanner",
            f"Checked {scanned} Python files: {len(findings)} failure point(s) of {len(by_type)} kind(s)",
            status="completed", duration_ms=int((time.time() - started) * 1000),
            output_summary=", ".join(f"{checks.FAILURE_TYPES[k]['title']} x{v}" for k, v in by_type.items())[:240],
            details={"tool": f"{len(checks.FAILURE_TYPES)} fixed AST checks, each mapped to a CWE (no AI)",
                     "test_files_skipped": scan_notes["test_files_skipped"]},
        )

        started = time.time()
        step("Failure Spread", lambda: self.spread(index, findings))
        reached = sorted({e for f in findings for e in f.entrypoints})
        state.add_trace(
            "Failure Spread",
            f"Traced callers for {sum(1 for f in findings if f.symbol)} failure point(s); {len(reached)} entry point(s) can be hit",
            duration_ms=int((time.time() - started) * 1000),
            details={"tool": "AST call graph (no AI)", "entrypoints": reached[:10]},
        )

        weight = {"high": 3, "medium": 2, "low": 1}
        type_order = sorted(by_type, key=lambda k: (-weight[checks.FAILURE_TYPES[k]["severity"]] * min(by_type[k], 3), k))
        kinds = type_order[:MAX_RESEARCH_TYPES]
        started = time.time()
        groups, research_notes, backend = step("Solution Research", lambda: self.research(kinds))
        papers_found = sum(len(g["papers"]) for g in groups)
        n_options = sum(len(g["options"]) for g in groups)
        state.add_trace(
            "Solution Research",
            f"{papers_found} paper(s) back {sum(1 for g in groups for o in g['options'] if o['paper_ids'])} of "
            f"{n_options} known solution(s) for {len(groups)} failure kind(s), from {backend}",
            status="completed" if papers_found else "warning",
            duration_ms=int((time.time() - started) * 1000),
            details={"tool": "arXiv, Semantic Scholar, OpenAlex; a paper counts only if it names the solution",
                     "queries": {g["type"]: g["queries"] for g in groups}},
        )

        started = time.time()
        ranked_list = step("Solution Ranking", lambda: [self.rank(g) for g in groups])
        ranked = {s["type"]: s for s in ranked_list}
        state.add_trace(
            "Solution Ranking",
            "; ".join(f"{s['title']}: {next(o['name'] for o in s['options'] if o['chosen'])}" for s in ranked_list if s["chosen"])[:300]
            or "No failure kinds to rank",
            duration_ms=int((time.time() - started) * 1000),
            details={"tool": "Score from research support, paper match and work needed (no AI)", "formula": solutions.FORMULA},
        )

        picked = self.pick_for_fixes(findings, [k for k in kinds if ranked.get(k, {}).get("chosen")])
        started = time.time()
        fixes_raw, source, reason = step("Fix Writer", lambda: self.advise(picked, ranked))
        state.add_trace(
            "Fix Writer",
            (f"AI wrote the chosen solution for {len(fixes_raw)} of {len(picked)} failure point(s)" if source == "llm"
             else "No failure points to fix" if source == "deterministic"
             else f"AI not available ({reason[:100]}); showing the chosen solution in words instead"),
            status="warning" if source == "fallback" else "completed",
            duration_ms=int((time.time() - started) * 1000),
            details={"tool": "AI model, 1 call" if source != "deterministic" else "none", "source": source,
                     **({"fallback_reason": reason} if reason else {})},
        )

        started = time.time()
        fixes = [self.critic(f, fixes_raw.get(f.id), ranked[f.type]) for f in picked]
        ai_fixes = [x for x in fixes if x["generated_by"] == "llm"]
        verification = {
            "fixes_checked": len(ai_fixes),
            "fixes_compiling": sum(1 for x in ai_fixes if x["checks"]["compiles"]),
            "failures_removed": sum(1 for x in ai_fixes if x["checks"]["failure_gone"]),
            "settings_in_code": sum(1 for x in ai_fixes if x["checks"]["settings_in_code"] is not False),
            "citations_removed": sum(x["checks"].get("citations_removed", 0) for x in ai_fixes),
            "notes_with_papers": sum(1 for x in fixes if x["why_it_works"] and x["cited_refs"]),
        }
        supports = [x["checks"]["abstract_support"] for x in ai_fixes if x["checks"]["abstract_support"] is not None]
        verification["avg_abstract_support"] = round(sum(supports) / len(supports), 2) if supports else None
        state.add_trace(
            "Fix Critic",
            (f"{verification['fixes_compiling']}/{len(ai_fixes)} fixes parse, {verification['failures_removed']}/{len(ai_fixes)} remove the "
             f"failure point, {verification['citations_removed']} invalid citation(s) removed") if ai_fixes
            else "Nothing to verify (no AI fixes)",
            status="completed" if not ai_fixes or verification["failures_removed"] == len(ai_fixes) else "warning",
            duration_ms=int((time.time() - started) * 1000),
            details={"tool": "Python parser + the same failure checks + settings and citation checks (no AI)", **verification},
        )

        all_dicts = [f.to_dict() for f in findings]
        score = checks.readiness(all_dicts)
        # Readiness if the chosen solution is applied at every place of a kind (computed with the same formula).
        for s in ranked_list:
            s["readiness_gain"] = checks.readiness([d for d in all_dicts if d["type"] != s["type"]])["score"] - score["score"]
            s["count"] = by_type.get(s["type"], 0)
        solved = {s["type"] for s in ranked_list if s["chosen"]}
        score["if_fixed"] = checks.readiness([d for d in all_dicts if d["type"] not in solved])["score"]
        fix_by_type = {x["type"]: x for x in fixes}
        for s in ranked_list:
            s["fix"] = fix_by_type.get(s["type"])

        counts = {s: sum(1 for f in findings if checks.FAILURE_TYPES[f.type]["severity"] == s) for s in ("high", "medium", "low")}
        types = []
        for key in type_order:
            info = checks.FAILURE_TYPES[key]
            types.append({"type": key, "title": info["title"], "cwe": info["cwe"], "cwe_name": info["cwe_name"],
                          "cwe_url": f"https://cwe.mitre.org/data/definitions/{info['cwe'].split('-')[1]}.html",
                          "severity": info["severity"], "why": info["why"], "fix": info["fix"], "count": by_type[key]})
        return {
            "type": "failure_analysis",
            "summary": (f"{len(findings)} failure points of {len(by_type)} kinds in {scanned} files. "
                        f"Launch readiness {score['score']}/100: {score['band'].lower()}.") if findings
                       else f"No failure points found by the {len(checks.FAILURE_TYPES)} checks in {scanned} files.",
            "readiness": score,
            "counts": {**counts, "total": len(findings), "files_scanned": scanned, "test_files_skipped": scan_notes["test_files_skipped"]},
            "failure_types": types,
            "findings": [f.to_dict() for f in findings[:MAX_FINDINGS]],
            "solutions": ranked_list,
            "solution_formula": solutions.FORMULA,
            "research_backend": backend,
            "fixes": fixes,
            "verification": verification,
            "notes": research_notes,
            "checks_catalog": [{"type": k, "title": v["title"], "cwe": v["cwe"], "severity": v["severity"]}
                               for k, v in checks.FAILURE_TYPES.items()],
            "generation_source": source if source != "deterministic" else "deterministic",
            "fallback_reason": reason,
            "provenance": {"findings": "deterministic", "readiness": "deterministic", "spread": "deterministic",
                           "research": "live search" if papers_found else "none", "ranking": "deterministic",
                           "fixes": source},
            "local_repo_path": repo_path,
            "indexed_summary": index.get_summary(),
        }


failure_simulator = FailureSimulatorAgent()
