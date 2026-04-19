import { useAuthedData } from "../hooks";

export default function AuditLog() {
  const { audits } = useAuthedData();
  return (
    <div className="card">
      <h2>Immutable Audit Log</h2>
      <p className="muted">Full tenant-level activity trace for compliance and governance.</p>
      {(audits.data || []).map((item: any) => (
        <div className="timeline-item" key={item.id}>
          <div>
            <span className="badge">{item.action_type}</span> <b>{item.resource_type}</b> #{item.resource_id}
          </div>
          <div className="muted">
            user #{item.user_id} | {new Date(item.created_at).toLocaleString()}
          </div>
        </div>
      ))}
    </div>
  );
}
