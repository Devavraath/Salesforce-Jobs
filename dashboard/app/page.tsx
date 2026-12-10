import Dashboard from "@/components/Dashboard";
import { loadDashboard } from "@/lib/data";


export default function Page() {
  const data = loadDashboard();
  if (!data || !data.lastRun) {
    return (
      <main className="page viz-root">
        <h1>Salesforce jobs in India</h1>
        <p className="sub">No data yet. The daily run fills this in.</p>
      </main>
    );
  }
  return <Dashboard data={data} />;
}
