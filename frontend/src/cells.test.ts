import { expect, it } from 'vitest'
import { hex, shown } from './cells'

it('shows what the code says and what it means', () => {
  expect(shown({ r: '0x110u', v: 272, t: 'int' })).toEqual({ text: '0x110', more: '272' })
  expect(shown({ r: '8u', v: 8, t: 'int' })).toEqual({ text: '8', more: '' })
  expect(shown({ r: 'STANDARD_CAN', v: 0, t: 'symbol' })).toEqual({ text: 'STANDARD_CAN', more: '0' })
  expect(shown({ r: '(Com_IpduId_tuo)ComIPdu_X', v: 3, t: 'symbol' })).toEqual({ text: 'ComIPdu_X', more: '3' })
  expect(shown({ r: '&PduR_f', t: 'address' })).toEqual({ text: '&PduR_f', more: '' })
  expect(shown({ r: '(1u << 3)', v: 8, t: 'expression' })).toEqual({ text: '8', more: '(1u << 3)' })
})
it('has a hexadecimal form where it helps', () => {
  expect([hex(272), hex(3), hex('a'), hex(1.5)]).toEqual(['0x110', '', '', ''])
})
