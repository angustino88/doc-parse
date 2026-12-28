import { useEffect, useState } from 'react'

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

/** A chip that eats source code, while somebody waits. What really happens is said next to it, so this is only to look at. */
export function Muncher({ small }: { small?: boolean }) {
  const [joke, setJoke] = useState(() => Math.floor(Math.random() * JOKES.length))
  useEffect(() => {
    if (small) return
    const timer = setInterval(() => setJoke((now) => (now + 1) % JOKES.length), 4000)
    return () => clearInterval(timer)
  }, [small])
  return (
    <div className={`munch${small ? ' small-munch' : ''}`} aria-hidden>
      <svg viewBox={small ? '20 8 150 92' : '0 0 340 112'}>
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

/** For what is mostly there at once: only shown if it takes a moment, so that nothing flashes. */
export function Wait({ text }: { text: string }) {
  return <div className="center wait" role="status"><Muncher /><p>{text}</p></div>
}
