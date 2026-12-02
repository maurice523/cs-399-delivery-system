import { Link, useParams } from 'react-router-dom'
import TopBar from '../components/TopBar.jsx'

// Placeholder for the case workspace (FR-4). It fills in once GET /api/exceptions/{id} exists.
export default function Case() {
  const { id } = useParams()
  return (
    <>
      <TopBar />
      <main className="page case-page">
        <p>
          <Link to="/queue">← Back to the queue</Link>
        </p>
        <h1>Case {id}</h1>
        <p className="muted">The case workspace (owner, actions, timeline and customer updates) is coming in the next step.</p>
      </main>
    </>
  )
}
