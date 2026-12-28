import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react'

const FOOD = ['.c', '.h', '{ }', '0xFF', '#if', '1u<<3']
const JOKES = [
  'Chewing on the headers. They are a bit dry.',
  'Counting the bits. Twice, to be sure.',
  'Looking for the semicolon that somebody lost.',
  'Asking the watchdog to stay calm.',
  'Reminding the NVRAM of what it forgot.',
  'Waking up the CAN bus. It wants five more minutes.',
  'Reading the comments. Somebody wrote “temporary” in 2009.',
  'Untangling macros in macros in macros.',
  'Asking the Dem how that made it feel.',
]

const TIME = 4000
const jokeNow = () => Math.floor(Date.now() / TIME) % JOKES.length

/** A chip that eats source code. It only knows the time, so it goes on where it was when another page begins to wait. */
function Muncher({ small }: { small?: boolean }) {
  const [joke, setJoke] = useState(jokeNow)
  useEffect(() => {
    if (small) return
    const timer = setInterval(() => setJoke(jokeNow()), 500)
    return () => clearInterval(timer)
  }, [small])
  const svg = useRef<SVGSVGElement>(null)
  useLayoutEffect(() => { for (const animation of svg.current?.getAnimations({ subtree: true }) ?? []) animation.startTime = 0 }, [])
  return (
    <div className={`munch${small ? ' small-munch' : ''}`} aria-hidden>
      <svg ref={svg} viewBox={small ? '20 8 150 92' : '0 0 340 112'}>
        {FOOD.map((text, i) => (
          <g key={text} className="munch-food" style={{ animationDelay: `${i * -1.1}s` }}>
            <rect x="0" y="50" width="44" height="26" rx="4" /><text x="22" y="67">{text}</text>
          </g>
        ))}
        <g className="munch-body">
          {[44, 58, 72, 86].map((x, i) => <rect key={x} className="munch-leg" x={x} y="88" width="5" height="14" rx="2" style={{ animationDelay: `${(i % 2) * -.275}s` }} />)}
          <path d="M34 66h68v18a7 7 0 0 1-7 7H41a7 7 0 0 1-7-7z" />
          <g className="munch-top">
            <path d="M34 62V31a7 7 0 0 1 7-7h54a7 7 0 0 1 7 7v31l-8-5-8 5-8-5-8 5-8-5-8 5-8-5-6 5z" />
            <g className="munch-eyes"><circle cx="66" cy="40" r="8" /><circle cx="88" cy="40" r="8" /></g>
            <g className="munch-pupils"><circle cx="69" cy="41" r="3.5" /><circle cx="91" cy="41" r="3.5" /></g>
          </g>
        </g>
        <text className="munch-burp" x="72" y="16">burp;</text>
      </svg>
      {!small && <p className="muted small">{JOKES[joke]}</p>}
    </div>
  )
}

interface Props {
  /** What happens, such as "Loading from GitHub" */
  text: string
  /** From 0 to 1. Without it, nobody knows how long it takes */
  progress?: number
  /** In one line, for a part of a page */
  small?: boolean
  /** Shown at once, because it surely takes a moment. All else waits a little, so that nothing flashes */
  now?: boolean
  children?: ReactNode
}

const LATE = 350
// How many are in sight, and when the last one went. One wait often follows another, and the chip shall not blink between them
const shown = { count: 0, gone: 0 }

/** If it waits a little before it is in sight. */
function useLate(now = false): boolean {
  const [late] = useState(() => !now && !shown.count && Date.now() - shown.gone > LATE)
  useEffect(() => {
    let there = false
    const timer = setTimeout(() => { there = true; shown.count++ }, late ? LATE : 0)
    return () => { clearTimeout(timer); if (there) { shown.count--; shown.gone = Date.now() } }
  }, [late])
  return late
}

/** The one thing to show while somebody waits, whatever is loaded: from this PC, from GitHub or Bitbucket, or from the server. */
export function Loading({ text, progress, small, now, children }: Props) {
  const late = useLate(now) ? ' late' : ''
  if (small) return <div className={`loading-small${late}`} role="status"><Muncher small /><span>{text}…</span></div>
  return (
    <div className={`loading${late}`}>
      <Muncher />
      <p role="status">{text}</p>
      <progress value={progress} aria-label={text} />
      {children}
    </div>
  )
}
