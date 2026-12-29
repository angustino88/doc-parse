import { ARXML, href } from './route'

/** The two tools that work on a project. The first page asks for one, and the switch at the top changes it. */
export const TOOLS = {
  code: { name: 'Doc Parse', short: 'Review the generated code', says: 'Reads the C, header and CSV files of the BSW modules: what changed between two versions, what each line means, and any event, DTC or signal. Makes Excel, Word and JSON from them.' },
  arxml: { name: 'ARXML Generator', short: 'Change or make ARXML', says: 'Edits the ECUC values: Dem, FiM, Dcm, NvM, Com and all other modules, by hand, from an Excel or CSV list, or from a DBC file. Your build tool generates the code from them.' },
} as const
export type Tool = keyof typeof TOOLS

const KEY = 'tool'
export const readTool = (): Tool => { try { return localStorage.getItem(KEY) === 'arxml' ? 'arxml' : 'code' } catch { return 'code' } }
export const rememberTool = (tool: Tool) => { try { localStorage.setItem(KEY, tool) } catch { /* Doc Parse is chosen next time */ } }

/** The address of a project in a tool. Without a variant, the project opens its first one. */
export const toolHref = (tool: Tool, project: string, variant?: string) => href(project, tool === 'arxml' ? ARXML : variant)
