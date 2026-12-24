import { SimulationListPage } from './SimulationListPage'
import { SimulationDetailPage } from './SimulationDetailPage'

interface SimulationsPageProps {
  /** The Simulation to review, or null for the list. */
  simulationId: string | null
}

/** `/portfolio/simulations` (list and Training Record) and `/portfolio/simulations/:id` (one Simulation). */
export function SimulationsPage({ simulationId }: SimulationsPageProps) {
  const id = simulationId === null ? NaN : Number(simulationId)
  return Number.isInteger(id) ? <SimulationDetailPage simulationId={id} /> : <SimulationListPage />
}
