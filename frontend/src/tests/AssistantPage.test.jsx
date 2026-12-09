import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AssistantPage from '../pages/AssistantPage'
import { assistantApi } from '../api/assistantApi'

vi.mock('../api/assistantApi', () => ({
  assistantApi: {
    getHealth: vi.fn(),
    getSuggestions: vi.fn(),
    chat: vi.fn(),
  },
}))

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      actor_id: 'viewer-1',
      username: 'viewer_fac1',
      role: 'viewer',
      allowed_facility_ids: ['fac-1'],
    },
    loading: false,
  }),
}))

describe('AssistantPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    assistantApi.getSuggestions.mockResolvedValue({ suggestions: [] })
  })

  it('renders simulated data notice, authenticated session badge, and grounded answer flow', async () => {
    assistantApi.getHealth.mockResolvedValue({
      status: 'ok',
      gemini_configured: true,
      model: 'gemini-3.5-flash-lite',
      timeout_seconds: 20,
      read_only_mode: true,
    })
    assistantApi.chat.mockResolvedValue({
      request_id: 'AI-test123',
      answer: 'Metro Care Hospital has 6 available vials (SIMULATED).',
      intent: 'inventory',
      ai_mode: 'gemini_grounded',
      gemini_used: true,
      grounding_status: 'grounded',
      model: 'gemini-3.5-flash-lite',
      latency_ms: 42.5,
      sources: ['InventoryAnalyticsService'],
      data_gaps: [],
      authorized_facility_ids: ['fac-1'],
    })

    render(<AssistantPage />)

    expect(screen.getByText('SIMULATED DATA')).toBeInTheDocument()
    expect(screen.getByText('Authenticated Session (viewer_fac1 · viewer)')).toBeInTheDocument()
    expect(screen.queryByLabelText('Authorization Bearer Token')).not.toBeInTheDocument()

    const input = screen.getByLabelText('Assistant Question')
    fireEvent.change(input, { target: { value: 'Which medicines are critical?' } })
    fireEvent.submit(input.closest('form'))

    await waitFor(() => {
      expect(screen.getByText('Metro Care Hospital has 6 available vials (SIMULATED).')).toBeInTheDocument()
    })
    expect(screen.getByText('InventoryAnalyticsService')).toBeInTheDocument()
    expect(screen.getByText('grounded')).toBeInTheDocument()
  })

  it('shows error banner and retry button on API failure', async () => {
    assistantApi.getHealth.mockResolvedValue({
      status: 'degraded_fallback_only',
      gemini_configured: false,
      model: 'gemini-3.5-flash-lite',
    })
    assistantApi.chat.mockRejectedValueOnce({ message: 'Authentication required' })

    render(<AssistantPage />)
    fireEvent.click(screen.getByText('Which medicines are at critical stock levels?'))

    await waitFor(() => {
      expect(screen.getByText('Authentication required')).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('displays hybrid retrieval mode, structured sources, and document RAG citations cleanly', async () => {
    assistantApi.getHealth.mockResolvedValue({
      status: 'ok',
      gemini_configured: true,
      model: 'gemini-3.5-flash-lite',
    })
    assistantApi.chat.mockResolvedValue({
      request_id: 'AI-hybrid1',
      answer: 'FAC-001 is critical due to 6 vials remaining and <3 day critical threshold (SIMULATED).',
      intent: 'stockout_prediction',
      ai_mode: 'gemini_grounded',
      gemini_used: true,
      grounding_status: 'grounded',
      retrieval_mode: 'hybrid',
      rag_status: 'operational_atlas_vector',
      vector_backend: 'atlas_vector_search',
      model: 'gemini-3.5-flash-lite',
      latency_ms: 55.2,
      sources: ['InventoryAnalyticsService', 'INTELLIGENCE_ENGINE.md'],
      structured_sources: [
        {
          source_type: 'structured_inventory',
          source_name: 'InventoryAnalyticsService',
          retrieval_timestamp: '2026-12-09T10:00:00Z',
          entity_scope: 'FAC-001',
        },
      ],
      document_sources: [
        {
          source_type: 'document_rag',
          source_name: 'INTELLIGENCE_ENGINE.md',
          document_name: 'INTELLIGENCE_ENGINE.md',
          section_title: '1. Inventory Stock Classification & Safety Thresholds',
          chunk_id: 'doc-intelligence-engine::abc12345::0',
          content_hash: 'abc12345',
          retrieval_timestamp: '2026-12-09T10:00:00Z',
        },
      ],
      data_gaps: [],
      authorized_facility_ids: ['fac-1'],
    })

    render(<AssistantPage />)
    const input = screen.getByLabelText('Assistant Question')
    fireEvent.change(input, { target: { value: 'Why is FAC-001 at critical risk?' } })
    fireEvent.submit(input.closest('form'))

    await waitFor(() => {
      expect(screen.getByText('mode: hybrid')).toBeInTheDocument()
    })
    expect(screen.getByText('rag: operational_atlas_vector')).toBeInTheDocument()
    expect(
      screen.getByText('INTELLIGENCE_ENGINE.md · 1. Inventory Stock Classification & Safety Thresholds')
    ).toBeInTheDocument()
    expect(screen.getByText('Retrieval Mode: hybrid')).toBeInTheDocument()
  })
})
