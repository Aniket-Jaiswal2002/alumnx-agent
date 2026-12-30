import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(cleanup)
// Newer browsers return a promise here, which must not leak out of a React effect.
Element.prototype.scrollIntoView = (() => Promise.resolve()) as unknown as () => void
