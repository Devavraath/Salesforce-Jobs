import Link from "next/link";
import Tracker from "@/components/Tracker";
import { loadTracker } from "@/lib/tracker";


export default function TrackerPage() {
  const data = loadTracker();
  return (
    <main className="page viz-root">
      <nav className="topnav"><Link href="/">Dashboard</Link><span aria-current="page">Daily tracker</span></nav>
      {!data || !data.days.length ? (
        <>
          <h1>Daily tracker</h1>
          <p className="sub">No daily runs recorded yet.</p>
        </>
      ) : (
        <Tracker data={data} />
      )}
    </main>
  );
}
