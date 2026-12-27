import { memo } from 'react'
import { marked, type Range, tokens } from './highlight'

export const CodeText = memo(function CodeText({ text, file, parts }: { text: string; file: string; parts?: Range[] | null }) {
  return marked(tokens(text, file), parts).map((t, i) => {
    const look = t.kind && `code-${t.kind}`
    return t.mark ? <mark key={i} className={look}>{t.text}</mark> : look ? <span key={i} className={look}>{t.text}</span> : t.text
  })
})
