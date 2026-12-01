import { useState } from 'react'
import TraceView from '../components/TraceView.jsx'
import { Bar, More, SafeLink, Score, Source, Tabs, Tag, plainText, useScrollTo } from '../components/ui.jsx'
import { FlowGraph, HBars, SplitBar } from '../components/charts.jsx'

const SEV_TONE = { high: 'risk', medium: 'warn', low: '' }
const SEV_CHART = { high: 'risk', medium: 'warn', low: 'low' }
const SEV_RANK = { high: 0, medium: 1, low: 2 }
const SOURCE_NAMES = { arxiv: 'arXiv', semantic_scholar: 'Semantic Scholar', openalex: 'OpenAlex' }
const cweUrl = (cwe) => `https://cwe.mitre.org/data/definitions/${String(cwe).split('-')[1]}.html`

function authors(list, n = 3) {
  const a = (list || []).filter(Boolean)
  return a.slice(0, n).join(', ') + (a.length > n ? ' et al.' : '')
}

function Code({ code, start = 1, mark, tone = '' }) {
  const lines = String(code || '').replace(/\n$/, '').split('\n')
  return (
    <div className={`codebox ${tone}`}>
      <pre>{lines.map((l, i) => (
        <div className="ln" key={i} style={start + i === mark ? { background: 'color-mix(in srgb, var(--risk) 12%, transparent)' } : undefined}>
          <span>{start ? start + i : ''}</span><span>{l || ' '}</span>
        </div>
      ))}</pre>
    </div>
  )
}

function Cwe({ id }) {
  return <SafeLink href={cweUrl(id)}><span className="mono tiny">{id}</span></SafeLink>
}

function Where({ f }) {
  return <span className="mono tiny muted">{f.file_path}:{f.line}{f.symbol ? ` · ${f.symbol}()` : ''}</span>
}

/** Entry points -> functions that hold failure points -> kinds of failure. */
function SpreadGraph({ out, goTo }) {
  const findings = out.findings || []
  const entries = new Map(), funcs = new Map(), kinds = new Map(), edges = new Set()
  for (const f of findings) {
    const fid = `f:${f.file_path}:${f.symbol}`
    const worst = funcs.get(fid)?.sev
    if (!funcs.has(fid) || SEV_RANK[f.severity] < SEV_RANK[worst]) {
      funcs.set(fid, { id: fid, label: f.symbol ? `${f.symbol}()` : f.file_path, sub: f.symbol ? f.file_path : 'module settings', tone: SEV_CHART[f.severity], sev: f.severity })
    }
    kinds.set(`k:${f.type}`, { id: `k:${f.type}`, label: f.title, sub: f.cwe, tone: SEV_CHART[f.severity] })
    edges.add(`${fid}|k:${f.type}`)
    for (const e of f.entrypoints || []) {
      const [file, name] = e.includes(':') ? e.split(':') : ['', e]
      if (name === f.symbol) continue
      entries.set(`e:${e}`, { id: `e:${e}`, label: `${name}()`, sub: file, tone: 'accent' })
      edges.add(`e:${e}|${fid}`)
    }
  }
  const columns = [
    { title: 'Entry points (what users call)', nodes: [...entries.values()] },
    { title: 'Code with a failure point', nodes: [...funcs.values()].sort((x, y) => SEV_RANK[x.sev] - SEV_RANK[y.sev]) },
    { title: 'Kind of failure', nodes: [...kinds.values()] },
  ].filter((c) => c.nodes.length)
  if (!findings.length) return null
  return (
    <div className="card pad stack">
      <div className="row between"><h3>How a failure spreads</h3><span className="tiny muted">From the call graph, no AI. Hover a box to follow its path, click it for details.</span></div>
      <FlowGraph columns={columns} edges={[...edges].map((e) => e.split('|'))} onPick={(n) => {
        const [kind, ...rest] = n.id.split(':')
        const value = rest.join(':')
        if (kind === 'k') goTo('points', { by: 'type', value, label: n.label })
        else if (kind === 'f') goTo('points', { by: 'func', value, label: n.label })
        else goTo('points', { by: 'entry', value, label: `reached from ${n.label}` })
      }} />
    </div>
  )
}

function Overview({ out, goTo }) {
  const r = out.readiness || {}
  const c = out.counts || {}
  const v = out.verification || {}
  const sols = out.solutions || []
  const papers = sols.reduce((n, g) => n + g.papers.length, 0)
  const tone = r.score >= 85 ? 'good' : r.score >= 60 ? 'warn' : 'risk'
  const lost = (sev) => (r.penalties || []).filter((p) => p.severity === sev).reduce((n, p) => n + p.points, 0)
  const byFile = {}
  for (const f of out.findings || []) {
    const row = byFile[f.file_path] || (byFile[f.file_path] = { high: 0, medium: 0, low: 0 })
    row[f.severity] += 1
  }
  const fileRows = Object.entries(byFile)
    .map(([file, n]) => ({ key: file, label: file, value: n.high + n.medium + n.low,
      parts: [{ value: n.high, tone: 'risk' }, { value: n.medium, tone: 'warn' }, { value: n.low, tone: 'low' }],
      tip: `${file}: ${n.high} high, ${n.medium} medium, ${n.low} low. Click for details` }))
    .sort((x, y) => y.value - x.value)
  return (
    <div className="stack-lg">
      <div className="card pad-lg verdict">
        <div className="stack" style={{ gap: 10 }}>
          <div className="eyebrow">Launch readiness</div>
          <Score value={r.score ?? 0} max={100} tone={tone} />
          <div className={`state ${tone}`}>{r.band}</div>
        </div>
        <div className="stack">
          <div className="eyebrow">Where the 100 points went</div>
          <SplitBar unit=" pts" total={100} parts={[
            { label: 'Score left', value: r.score ?? 0, tone: 'good' },
            { label: `High (${c.high || 0} found)`, value: lost('high'), tone: 'risk' },
            { label: `Medium (${c.medium || 0})`, value: lost('medium'), tone: 'warn' },
            { label: `Low (${c.low || 0})`, value: lost('low'), tone: 'low' },
          ]} />
          <More label="How is this computed?">
            <p className="small muted" style={{ marginTop: 0 }}>{r.formula} Computed in code, no AI.</p>
          </More>
        </div>
      </div>

      <div className="grid g2">
        <div className="card pad stack">
          <h3>Failure points by kind</h3>
          <HBars rows={(out.failure_types || []).map((t) => ({ key: t.type, label: t.title, sub: t.cwe, value: t.count, tone: SEV_CHART[t.severity],
            tip: `${t.title} (${t.cwe}): ${t.count} found, ${t.severity}. Click for details` }))}
            onPick={(r) => goTo('points', { by: 'type', value: r.key, label: r.label })}
            legend={[{ label: 'High', tone: 'risk' }, { label: 'Medium', tone: 'warn' }, { label: 'Low', tone: 'low' }]} />
        </div>
        <div className="card pad stack">
          <div className="row between"><h3>Where they are</h3><span className="tiny muted">{c.files_scanned} files scanned</span></div>
          <HBars rows={fileRows} labelWidth={170} onPick={(r) => goTo('points', { by: 'file', value: r.key, label: r.key })} legend={[{ label: 'High', tone: 'risk' }, { label: 'Medium', tone: 'warn' }, { label: 'Low', tone: 'low' }]} />
        </div>
      </div>

      <SpreadGraph out={out} goTo={goTo} />

      <div className="grid g3">
        <button type="button" className="card stat" style={{ textAlign: 'left', cursor: 'pointer' }} onClick={() => goTo('solutions')}>
          <div className="value">{papers}</div>
          <div className="label">research papers behind the solutions for {sols.length} kinds of failure</div>
        </button>
        <button type="button" className="card stat" style={{ textAlign: 'left', cursor: 'pointer' }} onClick={() => goTo('solutions')}>
          <div className="value">{r.score}<small> to {r.if_fixed ?? r.score}</small></div>
          <div className="label">readiness now, and if the chosen solutions are applied</div>
        </button>
        <button type="button" className="card stat" style={{ textAlign: 'left', cursor: 'pointer' }} onClick={() => goTo('solutions')}>
          <div className="value">{v.fixes_checked ? <>{v.failures_removed}<small>/ {v.fixes_checked}</small></> : sols.length}</div>
          <div className="label">{v.fixes_checked ? 'fixes that remove the problem (checked in code)' : 'solutions chosen from research (AI code not available)'}</div>
        </button>
      </div>

      <div className="card pad"><More label="Table view: every kind with its CWE entry">
        <div className="table-wrap">
          <table className="tbl">
            <thead><tr><th>Failure</th><th>Weakness</th><th>Level</th><th>Found</th></tr></thead>
            <tbody>
              {(out.failure_types || []).map((t) => (
                <tr key={t.type}>
                  <td><div style={{ fontWeight: 600 }}>{t.title}</div><div className="tiny muted">{t.why}</div></td>
                  <td><Cwe id={t.cwe} /><div className="tiny muted">{t.cwe_name}</div></td>
                  <td><Tag tone={SEV_TONE[t.severity]}>{t.severity}</Tag></td>
                  <td className="mono">{t.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </More></div>
    </div>
  )
}

function Point({ f, goTo, hasFix }) {
  return (
    <div className="card pad stack" id={`point-${f.id}`}>
      <div className="row between">
        <div className="row">
          <span className="mono" style={{ fontWeight: 600 }}>{f.id}</span>
          <strong style={{ fontWeight: 650 }}>{f.title}</strong>
          <Tag tone={SEV_TONE[f.severity]}>{f.severity}</Tag>
          <Cwe id={f.cwe} />
        </div>
        <Where f={f} />
      </div>
      <div className="mono small soft" style={{ padding: '6px 10px', overflowX: 'auto', whiteSpace: 'pre' }}>{f.code_line}</div>
      <div className="small"><strong style={{ fontWeight: 600 }}>If it fails: </strong>{f.scenario}</div>
      {(f.callers || []).length > 0 && (
        <div className="row tiny">
          <span className="muted">Reached from</span>
          {f.callers.map((c, i) => <Tag key={i}>{c.symbol}() · {c.file}</Tag>)}
          {(f.entrypoints || []).length > 0 && <Tag tone="risk">{f.entrypoints.length} entry point{f.entrypoints.length > 1 ? 's' : ''}</Tag>}
        </div>
      )}
      <div className="row">
        <More label="Show the code">
          <Code code={f.context_code} start={f.context_start} mark={f.line} />
        </More>
        {hasFix && <button type="button" className="chip" onClick={() => goTo('solutions', { by: 'type', value: f.type, label: f.title })}>See the solution</button>}
      </div>
    </div>
  )
}

const MATCH = {
  type: (f, v) => f.type === v,
  func: (f, v) => `${f.file_path}:${f.symbol}` === v,
  file: (f, v) => f.file_path === v,
  entry: (f, v) => (f.entrypoints || []).includes(v),
}

function Points({ out, focus, goTo }) {
  const [level, setLevel] = useState('all')
  const all = out.findings || []
  const focused = focus ? all.filter((f) => MATCH[focus.by]?.(f, focus.value)) : all
  const list = focused.filter((f) => level === 'all' || f.severity === level)
  const fixed = new Set((out.solutions || []).map((x) => x.type))
  return (
    <div className="stack-lg">
      {focus && (
        <div className="focus-bar">
          <span>Showing {focused.length} failure point{focused.length === 1 ? '' : 's'}: <strong>{focus.label}</strong></span>
          <button type="button" className="chip" onClick={() => goTo('points')}>Show all {all.length}</button>
        </div>
      )}
      <div className="row">
        {['all', 'high', 'medium', 'low'].map((l) => (
          <button key={l} className={`chip ${level === l ? 'on' : ''}`} onClick={() => setLevel(l)}>
            {l === 'all' ? `All (${focused.length})` : `${l} (${focused.filter((f) => f.severity === l).length})`}
          </button>
        ))}
        <span className="tiny muted">"If it fails" is built from the call graph, not by AI.</span>
      </div>
      {list.map((f) => <Point key={f.id} f={f} goTo={goTo} hasFix={fixed.has(f.type)} />)}
      {!list.length && <div className="empty">Nothing at this level.</div>}
    </div>
  )
}

const WORK_NAME = { small: 'Small', medium: 'Medium', large: 'Large' }

/** The answer to "what parameters is the solution chosen on?", shown once above the cards. */
function HowChosen({ out }) {
  const r = out.readiness || {}
  const params = [
    ['Research support', '50 points', 'How many papers found live back this solution. Full points at 3 papers.'],
    ['Paper match', '30 points', 'How close the best of those papers is to this problem, compared with the other options.'],
    ['Work needed', '20 points', 'Small 20, medium 10, large 0 (lines to change, new library or not).'],
  ]
  return (
    <div className="card pad stack">
      <div className="row between">
        <h3>How a solution is chosen</h3>
        {r.if_fixed !== undefined && <span className="small">Readiness <strong>{r.score}</strong> now, <strong>{r.if_fixed}</strong> if the chosen solutions are applied</span>}
      </div>
      <div className="grid g3">
        {params.map(([name, pts, text]) => (
          <div key={name} className="soft stack" style={{ padding: '10px 12px', gap: 4 }}>
            <div className="row between"><strong style={{ fontWeight: 600 }}>{name}</strong><span className="mono tiny">{pts}</span></div>
            <div className="tiny muted">{text}</div>
          </div>
        ))}
      </div>
      <div className="tiny muted">Each kind of failure has 2 or 3 known solutions. The one with the highest score is chosen, all in code. Then the AI writes it as code and code checks the result: it parses, the same check passes, its settings appear in the code, and every citation is a paper that was found.</div>
    </div>
  )
}

function PaperRow({ p, options, first }) {
  const names = (p.backs || []).map((k) => (options.find((o) => o.key === k) || {}).name).filter(Boolean)
  return (
    <div className="paper" style={{ gridTemplateColumns: '38px minmax(0, 1fr)' }}>
      <span className="ref">{p.ref}</span>
      <div className="stack" style={{ gap: 4 }}>
        <SafeLink href={p.url}><span className="paper-title">{p.title}</span></SafeLink>
        <div className="tiny muted">{authors(p.authors)}{p.year ? ` · ${p.year}` : ''} · {SOURCE_NAMES[p.source] || p.source}{p.citation_count ? ` · ${p.citation_count} citations` : ''}</div>
        <div className="tiny">Backs: {names.join(', ')}</div>
        {first && p.key_sentence && <div className="quote">"{p.key_sentence}"</div>}
        <More label="Abstract, links and reference">
          {!first && p.key_sentence && <div className="quote" style={{ marginBottom: 8 }}>"{p.key_sentence}"</div>}
          <p className="small" style={{ marginTop: 0 }}>{p.abstract || 'No abstract available.'}</p>
          <div className="paper-links" style={{ marginBottom: 6 }}>
            <SafeLink href={p.url}>Open paper</SafeLink>
            {p.pdf_url && <SafeLink href={p.pdf_url}>PDF</SafeLink>}
            {p.doi && <SafeLink href={`https://doi.org/${p.doi}`}>DOI</SafeLink>}
          </div>
          <div className="mono tiny muted">{p.ieee}</div>
        </More>
      </div>
    </div>
  )
}

function Options({ sol }) {
  return (
    <div className="table-wrap">
      <table className="tbl">
        <thead><tr><th>Solution</th><th>Research support</th><th>Paper match</th><th>Work needed</th><th>Score</th></tr></thead>
        <tbody>
          {sol.options.map((o) => (
            <tr key={o.key} style={o.chosen ? { background: 'color-mix(in srgb, var(--accent) 7%, transparent)' } : undefined}>
              <td>
                <div className="row" style={{ gap: 6 }}><span style={{ fontWeight: o.chosen ? 650 : 500 }}>{o.name}</span>{o.chosen && <Tag tone="good">Chosen</Tag>}</div>
                <div className="tiny muted">{o.how}</div>
              </td>
              <td><span className="mono">{o.paper_count}</span> paper{o.paper_count === 1 ? '' : 's'}{o.refs.length > 0 && <span className="tiny muted"> ({o.refs.join(', ')})</span>}<div className="tiny muted">{o.parts.support} pts</div></td>
              <td>{o.paper_count ? `${Math.round(o.match_vs_best * 100)}% of best` : 'none'}<div className="tiny muted">{o.parts.match} pts</div></td>
              <td>{WORK_NAME[o.work]}<div className="tiny muted">{o.parts.work} pts</div></td>
              <td style={{ minWidth: 90 }}><div className="mono" style={{ fontWeight: 650 }}>{o.score}</div><Bar value={o.score} max={100} tone={o.chosen ? 'good' : ''} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function SolutionCard({ sol, f, picked, goTo }) {
  const x = sol.fix
  const chosen = sol.options.find((o) => o.chosen) || {}
  const ai = x?.generated_by === 'llm'
  const k = x?.checks || {}
  const mine = sol.papers.filter((p) => chosen.refs?.includes(p.ref))
  const others = sol.papers.filter((p) => !chosen.refs?.includes(p.ref))
  return (
    <div className={`card pad-lg stack ${picked ? 'picked' : ''}`} id={`sol-${sol.type}`}>
      <div className="row between">
        <div className="row">
          <h3>{sol.title}</h3>
          <Tag tone={SEV_TONE[sol.severity]}>{sol.severity}</Tag>
          <Cwe id={sol.cwe} />
          <button type="button" className="chip" onClick={() => goTo('points', { by: 'type', value: sol.type, label: sol.title })}>{sol.count} found in your code</button>
        </div>
        {sol.readiness_gain > 0 && <span className="small">+{sol.readiness_gain} readiness points if fixed everywhere</span>}
      </div>
      <p className="small" style={{ margin: 0 }}><strong style={{ fontWeight: 600 }}>Problem: </strong>{x?.what_can_go_wrong}</p>

      <Options sol={sol} />
      {sol.choice_reason && <div className="tiny muted">{sol.choice_reason}</div>}

      {x && (
        <div className="soft stack" style={{ padding: '12px 14px', gap: 8 }}>
          <div className="row between">
            <strong style={{ fontWeight: 650 }}>Chosen solution: {chosen.name}</strong>
            <div className="row">{f && <Where f={f} />}<Source value={ai ? 'llm' : 'fallback'} /></div>
          </div>
          <div className="small">{x.why_it_works ? plainText(x.why_it_works) : chosen.how}</div>
          {(x.settings || []).length > 0 && (
            <div className="table-wrap">
              <table className="tbl">
                <thead><tr><th>Setting</th><th>Value</th><th>Why</th>{ai && <th>In the code</th>}</tr></thead>
                <tbody>
                  {x.settings.map((st) => (
                    <tr key={st.name}>
                      <td className="mono">{st.name}</td><td className="mono">{st.value}</td>
                      <td className="tiny">{st.why}{!ai && <span className="muted"> (common starting value)</span>}</td>
                      {ai && <td><span className={`check ${st.in_code ? 'ok' : 'no'}`}>{st.in_code ? '✓ yes' : '✗ no'}</span></td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {ai && (
            <div className="row" style={{ gap: 6 }}>
              <span className={`check ${k.compiles ? 'ok' : 'no'}`}>{k.compiles ? '✓' : '✗'} Parses as Python</span>
              <span className={`check ${k.failure_gone ? 'ok' : 'no'}`}>{k.failure_gone ? '✓' : '✗'} Same check passes now</span>
              {k.settings_in_code !== null && <span className={`check ${k.settings_in_code ? 'ok' : 'no'}`}>{k.settings_in_code ? '✓' : '✗'} Settings are in the code</span>}
              <span className={`check ${k.citations_valid ? 'ok' : 'no'}`}>{k.citations_valid ? '✓' : '✗'} Citations are papers found</span>
            </div>
          )}
          {f && (
            <More label={ai && x.fixed_code ? 'Show the code: now and with the fix' : 'Show the code'}>
              {ai && x.fixed_code ? (
                <div className="grid g2">
                  <div className="stack" style={{ gap: 6 }}><div className="tiny muted">Code now</div><Code code={f.context_code} start={f.context_start} mark={f.line} tone="before" /></div>
                  <div className="stack" style={{ gap: 6 }}><div className="tiny muted">With the fix (not applied)</div><Code code={x.fixed_code} start={0} tone="after" /></div>
                </div>
              ) : <Code code={f.context_code} start={f.context_start} mark={f.line} />}
            </More>
          )}
        </div>
      )}

      {mine.length > 0 && (
        <div className="stack" style={{ gap: 0 }}>
          <div className="tiny muted">Papers behind the chosen solution</div>
          {mine.map((p, i) => <PaperRow key={p.ref} p={p} options={sol.options} first={i === 0} />)}
        </div>
      )}
      {others.length > 0 && (
        <More label={`Papers behind the other options (${others.length})`}>
          {others.map((p) => <PaperRow key={p.ref} p={p} options={sol.options} />)}
        </More>
      )}
      {!sol.papers.length && <div className="small muted">{sol.searched ? 'No paper that names one of these solutions was found. Nothing was invented in its place.' : 'Paper search did not run.'}</div>}
      <div className="tiny muted">Searched: {sol.queries.join(' · ')}{sol.dropped ? ` · ${sol.dropped} result${sol.dropped === 1 ? '' : 's'} left out (named no solution)` : ''}</div>
    </div>
  )
}

function Solutions({ out, focus, goTo }) {
  const byId = Object.fromEntries((out.findings || []).map((f) => [f.id, f]))
  const picked = focus?.by === 'type' ? focus.value : null
  useScrollTo(`sol-${picked}`, !!picked, focus)
  const list = out.solutions || []
  return (
    <div className="stack-lg">
      <HowChosen out={out} />
      {list.length > 0 && (
        <div className="card pad stack">
          <div className="row between"><h3>Score of each solution</h3><span className="tiny muted">papers live from {out.research_backend}</span></div>
          <HBars max={100} rows={list.flatMap((s) => s.options.map((o) => ({
            key: `${s.type}:${o.key}`, type: s.type, label: o.name, sub: s.title, value: o.score, display: `${o.score}`,
            tone: o.chosen ? 'good' : 'var(--line-strong)',
            tip: `${s.title}: ${o.name}, score ${o.score} (research ${o.parts.support}, match ${o.parts.match}, work ${o.parts.work})${o.chosen ? ', chosen' : ''}. Click for details`,
          })))} labelWidth={210} onPick={(r) => goTo('solutions', { by: 'type', value: r.type, label: r.sub })}
          legend={[{ label: 'Chosen', tone: 'good' }, { label: 'Other options', tone: 'var(--line-strong)' }]} />
        </div>
      )}
      {list.map((s) => <SolutionCard key={s.type} sol={s} f={s.fix ? byId[s.fix.id] : null} picked={picked === s.type} goTo={goTo} />)}
      {!list.length && <div className="empty">No failure points, so nothing to solve.</div>}
      {out.fallback_reason && <div className="tiny muted">AI code not available: {plainText(out.fallback_reason)}</div>}
      {(out.notes || []).length > 0 && <More label="Notes"><ul className="list small">{out.notes.map((n, i) => <li key={i}>{plainText(n)}</li>)}</ul></More>}
    </div>
  )
}

export default function FailureResult({ run }) {
  const state = run.result
  const out = state.final_output || {}
  const [tab, setTab] = useState('overview')
  const [focus, setFocus] = useState(null)
  if (out.type === 'error' || out.error) {
    return <div className="card pad"><h3>Could not run</h3><p className="small muted">{out.error}</p></div>
  }
  // Clicking a chart item opens a tab focused on that item.
  const go = (id, f = null) => { setTab(id); setFocus(f) }
  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'points', label: 'Failure points', count: (out.findings || []).length },
    { id: 'solutions', label: 'Solutions', count: (out.solutions || []).length },
    { id: 'trace', label: 'How it ran' },
  ]
  return (
    <div className="stack-lg fade-in">
      <div className="eyebrow">Report · session {state.session_id}</div>
      <Tabs tabs={tabs} value={tab} onChange={(id) => go(id)} />
      {tab === 'overview' && <Overview out={out} goTo={go} />}
      {tab === 'points' && <Points out={out} focus={focus} goTo={go} />}
      {tab === 'solutions' && <Solutions out={out} focus={focus} goTo={go} />}
      {tab === 'trace' && <TraceView state={state} calls={run.calls} />}
    </div>
  )
}
