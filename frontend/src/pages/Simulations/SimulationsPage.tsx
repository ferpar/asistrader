import { SimulationListPage } from './SimulationListPage'
import { SimulationDetailPage } from './SimulationDetailPage'

interface SimulationsPageProps {
  /** The Simulation to review, or null for the list. */
  simulationId: string | null
}

/** `/portfolio/simulations` (list and Training Record) and `/portfolio/simulations/:id` (one Simulation). */
export function SimulationsPage({ simulationId }: SimulationsPageProps) {
  if (simulationId !== null) {
    const id = Number(simulationId)
    if (!Number.isInteger(id) || id <= 0) {
      return (
        <section>
          <h2>Simulation not found</h2>
        </section>
      )
    }
    return <SimulationDetailPage simulationId={id} />
  }
  return <SimulationListPage />
}
