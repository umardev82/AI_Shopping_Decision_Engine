// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { FilterGroup } from './components/FilterGroup'

afterEach(cleanup)
const opts = [{ value: 'navy', label: 'Navy blue' }, { value: 'red', label: 'Red' }]

test('pick, clear and add a value', () => {
  const change = vi.fn(), add = vi.fn()
  const { rerender } = render(<FilterGroup id="c" label="Color" options={opts} value={null} onChange={change} onAdd={add} />)
  fireEvent.click(screen.getByText('Red'))
  expect(change).toHaveBeenLastCalledWith(opts[1])
  rerender(<FilterGroup id="c" label="Color" options={opts} value={opts[1]} onChange={change} onAdd={add} />)
  fireEvent.click(screen.getByText('Red'))
  expect(change).toHaveBeenLastCalledWith(null)
  const type = (v: string) => {
    fireEvent.click(screen.getByText('+ Add new'))
    fireEvent.change(screen.getByLabelText('New color'), { target: { value: v } })
    fireEvent.click(screen.getByText('Add'))
  }
  type(' Teal ')
  expect(add).toHaveBeenCalledWith('Teal')
  type('navy BLUE') // already in the list, so it is picked and not added twice
  expect(change).toHaveBeenLastCalledWith(opts[0])
  expect(add).toHaveBeenCalledTimes(1)
})
