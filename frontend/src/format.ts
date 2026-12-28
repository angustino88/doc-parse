export const number = (value: number) => value.toLocaleString('en')
export const plural = (count: number, one: string, many = `${one}s`) => `${number(count)} ${count === 1 ? one : many}`

/** The parts of a long name. A line can end after each of them. */
export const nameParts = (text: string) => text.split(/(?<=[_.])(?=[^_.])|(?<=[a-z\d])(?=[A-Z])/)
