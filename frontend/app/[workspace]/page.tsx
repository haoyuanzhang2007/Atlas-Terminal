import Terminal from "../terminal";
export function generateStaticParams() {
  return ["chart", "events", "cross", "risk", "status"].map((workspace) => ({ workspace }));
}
export default function Page() {
  return <Terminal direct />;
}
