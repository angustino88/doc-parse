import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import type { Hub } from './Arxml'
import { give, type NetworkPlan } from './arxml'
import { ChangeList } from './ArxmlChanges'
import { Loading } from './Muncher'
import { ErrorText, plural } from './ui'

const CHIPS = { new: ['new', 'New'], changed: ['changed', 'Changed'], same: ['', 'Same'], skipped: ['gone', 'Left out'], gone: ['', 'Not in the file'] } as const
const ORDER = { skipped: 0, new: 1, changed: 2, gone: 3, same: 4 }
const NOTHING = { node: '', controller: '', like_rx: '', like_tx: '', order: '' }

/** The messages of a DBC or KCD file go into Com, PduR, CanIf and EcuC. */
export function ArxmlNetwork({ hub }: { hub: Hub }) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [chosen, setChosen] = useState(NOTHING)
  const [done, setDone] = useState(0)
  const run = useMutation({
    mutationFn: ({ file, values, print }: { file: File; values: typeof NOTHING; print?: string }) =>
      give<NetworkPlan>(hub.project.id, 'network', file, { scope: hub.scope, ...values, ...(print ? { apply: true, print } : {}) }),
    onSuccess: async (plan) => { if (plan.done) { setDone(plan.total); await hub.changed() } },
  })
  const look = (file: File, values: typeof NOTHING) => { setDone(0); setFile(file); setChosen(values); run.mutate({ file, values }) }
  const plan = run.data
  const options = plan?.options
  const pick = (name: keyof typeof NOTHING, value: string) => look(file!, { ...chosen, [name]: value, ...(name === 'controller' ? { like_rx: '', like_tx: '' } : {}) })
  const count = (state: string) => plan?.messages.filter((m) => m.state === state).length ?? 0
  return (
    <div className="page">
      <h1>From a DBC file</h1>
      <p className="muted">Brings the messages and signals of a DBC or KCD file into Com, PduR, CanIf and EcuC. A message that is there is found by its CAN ID, and gets the lengths, places and cycles of the file. A new one is made like a message that is there, so its hardware object and all that the file does not say are the same. Nothing is deleted.</p>
      <div className="buttons">
        <button className={file ? '' : 'primary'} onClick={() => input.current?.click()}>{file ? 'Choose another file' : 'Choose a file'}</button>
        {file && <span className="wrap">{file.name}{options && <span className="muted">, {plural(options.messages, 'message')}</span>}</span>}
        <input ref={input} type="file" hidden aria-label="DBC or KCD file" accept=".dbc,.kcd" onChange={(e) => { const next = e.target.files?.[0]; e.target.value = ''; if (next) look(next, NOTHING) }} />
      </div>
      {options && file && (
        <div className="network-options">
          <label>Your ECU in the file
            <select value={chosen.node} onChange={(e) => pick('node', e.target.value)}><option value="">Choose one</option>{options.nodes.map((n) => <option key={n.name} value={n.name}>{n.name} ({n.rx} received, {n.tx} sent)</option>)}</select></label>
          {options.controllers.length > 1 && <label>CAN controller
            <select value={chosen.controller} onChange={(e) => pick('controller', e.target.value)}><option value="">Choose one</option>{options.controllers.map((c) => <option key={c}>{c}</option>)}</select></label>}
          {(['rx', 'tx'] as const).map((way) => options.models[way].length > 0 && <label key={way}>New {way === 'rx' ? 'received' : 'sent'} ones are like
            <select value={chosen[`like_${way}`]} onChange={(e) => pick(`like_${way}`, e.target.value)}><option value="">The one that fits best</option>{options.models[way].map((m) => <option key={m}>{m}</option>)}</select></label>)}
          <label title="AUTOSAR tools do not agree about this. If the files have such signals, it is learned from them.">ComBitPosition of a big-endian signal
            <select value={chosen.order} onChange={(e) => pick('order', e.target.value)}><option value="">{options.order && !chosen.order ? `As in these files: ${options.order === 'msb' ? 'highest' : 'lowest'} bit` : 'Not known from these files'}</option><option value="msb">The highest bit</option><option value="lsb">The lowest bit</option></select></label>
        </div>
      )}
      {run.isPending && <Loading small text="Comparing the file with the configuration" />}
      <ErrorText error={run.error} />
      {done > 0 && <p><strong className="good">✓ {plural(done, 'change')} taken over.</strong> <a href={hub.link('changes')}>Look at them, and save them to your PC</a></p>}
      {plan && !plan.done && !run.isPending && chosen.node && (
        <>
          {plan.errors.length > 0 && <div className="access-requests">{plan.errors.map((e) => <p key={e}>{e}</p>)}</div>}
          {plan.messages.length > 0 && <>
            <h2>Messages</h2>
            <p className="muted">{count('new')} new, {count('changed')} changed, {count('same')} the same{count('skipped') > 0 && `, ${count('skipped')} left out`}{count('gone') > 0 && `, ${count('gone')} not in the file`}</p>
            <table className="plain">
              <thead><tr><th>Message</th><th>CAN ID</th><th>Direction</th><th>What happens</th></tr></thead>
              <tbody>{[...plan.messages].sort((a, b) => ORDER[a.state] - ORDER[b.state]).map((m, i) => (
                <tr key={i}><td>{m.name}</td><td className="mono">0x{m.id.toString(16).toUpperCase()}{m.extended && ' ext.'}</td><td>{m.way === 'rx' ? 'Received' : 'Sent'}</td>
                  <td><span className={`chip ${CHIPS[m.state][0]}`}>{CHIPS[m.state][1]}</span> <span className="muted">{m.why}</span></td></tr>
              ))}</tbody>
            </table></>}
          {plan.notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}
          {!plan.errors.length && <>
            <div className="buttons"><button className="primary" disabled={!plan.total} onClick={() => run.mutate({ file: file!, values: chosen, print: plan.print })}>{plan.total ? `Take over ${plural(plan.total, 'change')}` : 'Nothing to take over'}</button></div>
            {plan.total > 0 && <><h2>Changes in the containers</h2><ChangeList changes={plan.changes} total={plan.total} hub={hub} /></>}
          </>}
        </>
      )}
    </div>
  )
}
