export const number = (value: number) => value.toLocaleString('en')
export const plural = (count: number, one: string, many = `${one}s`) => `${number(count)} ${count === 1 ? one : many}`
