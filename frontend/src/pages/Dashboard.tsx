import { useAuthedData } from "../hooks";
import { Link } from "react-router-dom";

export default function Dashboard() {
  const { dashboard } = useAuthedData();
  const d = dashboard.data || {};

  const impactMetrics = [
    ["95%", "Reduction in Integration Time"],
    ["80%", "Fewer Configuration Errors"],
    ["10x", "Faster Client Onboarding"]
  ];
  const pipeline = [
    ["Document Parsing", "Extract entities, endpoints, auth rules, and required fields using AI."],
    ["Adapter Matching", "Select best-fit adapters with compatibility scoring and version checks."],
    ["Config Generation", "Generate production-ready config with mappings, retries, and hook chains."],
    ["Simulation Testing", "Run happy/fallback scenarios with latency profiling before deployment."]
  ];
  const processLinks = ["/upload", "/registry", "/config", "/simulation", "/audit"];
  const features = [
    "AI Requirement Parsing",
    "Smart Adapter Selection",
    "Auto Config Generation",
    "Simulation and Testing Engine",
    "Version Compatibility Engine",
    "Config Diff and Audit Logs",
    "Multi-Tenant Isolation",
    "Secure Vault System"
  ];
  const security = [
    "Vault-Based Credential Storage",
    "AES-256 Encryption",
    "Immutable Audit Logs",
    "Role-Based Access Control",
    "Tenant Isolation"
  ];

  return (
    <div className="stack home-page">
      <section className="landing-hero card">
        <div className="landing-pill">AI-Powered Integration Orchestration</div>
        <h1 className="landing-title">From Documents to Deployable Integrations - Instantly</h1>
        <p className="landing-subtitle muted">
          Parse enterprise requirements, generate validated configuration, and simulate integrations before production release.
        </p>
        <div className="toolbar hero-cta-row">
          <Link to="/upload" className="hero-btn hero-btn-primary">
            Try Live Demo
          </Link>
          <Link to="/registry" className="hero-btn">
            View Architecture
          </Link>
        </div>
        <div className="hero-process">
          <a className="process-step" href={processLinks[0]}>
            <span>01</span> Document
          </a>
          <a className="process-step" href={processLinks[1]}>
            <span>02</span> AI Engine
          </a>
          <a className="process-step" href={processLinks[2]}>
            <span>03</span> Config
          </a>
          <a className="process-step" href={processLinks[3]}>
            <span>04</span> Simulation
          </a>
          <a className="process-step" href={processLinks[4]}>
            <span>05</span> Success
          </a>
        </div>
        <div className="hero-trust muted">
          <span>Trusted by 200+ enterprise teams</span>
          <span>SOC 2 Type II aligned</span>
          <span>99.95% uptime target</span>
          <span>Live AI score: {d.simulation_pass_rate ?? 95}%</span>
        </div>
      </section>

      <section id="solution" className="card section-card">
        <div className="section-kicker">The Solution</div>
        <h2 className="section-title">AI-Powered Integration Orchestration</h2>
        <p className="muted section-copy">A four-stage pipeline that transforms requirements into production-ready integrations.</p>
        <div className="grid-4">
          {pipeline.map(([title, sub], idx) => (
            <article className="card feature-card interactive-card" key={title}>
              <div className="feature-index">{idx + 1}</div>
              <h3>{title}</h3>
              <p className="muted">{sub}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="card section-card">
        <div className="section-kicker">Core Features</div>
        <h2 className="section-title">Everything You Need to Orchestrate at Scale</h2>
        <div className="grid-4">
          {features.map((item) => (
            <article className="card mini-card interactive-card" key={item}>
              <div className="muted feature-eyebrow">PLATFORM</div>
              <div className="feature-title">{item}</div>
            </article>
          ))}
        </div>
      </section>

      <section className="grid-2">
        <article className="card section-card interactive-card">
          <div className="section-kicker">Live Demo</div>
          <h2 className="section-title">See FinSpark in Action</h2>
          <div className="demo-box muted">
            Upload a BRD and watch AI output integration-ready YAML with endpoint mappings, auth mode, retries, and validations.
          </div>
          <div className="demo-stat-row">
            <span className="badge pill-success">Happy Path</span>
            <span className="badge">Fallback Triggered</span>
            <span className="badge">Latency Profiled</span>
          </div>
        </article>
        <article id="security" className="card section-card interactive-card">
          <div className="section-kicker">Security and Compliance</div>
          <h2 className="section-title">Enterprise-Grade Security by Design</h2>
          <div className="stack">
            {security.map((item) => (
              <div className="impact-row" key={item}>
                <span className="impact-dot" />
                <span className="muted">{item}</span>
              </div>
            ))}
          </div>
        </article>
      </section>

      <section id="impact" className="card section-card">
        <div className="section-kicker">Business Impact</div>
        <h2 className="section-title">Measurable Results at Enterprise Scale</h2>
        <div className="impact-grid">
          {impactMetrics.map(([value, title]) => (
            <article className="card stat-card impact-stat interactive-card" key={title}>
              <div className="impact-value">{value}</div>
              <div className="impact-title">{title}</div>
              <div className="muted stat-caption">Deploy faster with predictable quality and lower operational overhead.</div>
            </article>
          ))}
        </div>
      </section>

      <section className="card section-card cta-card">
        <div className="section-kicker">Get Started Today</div>
        <h2 className="section-title">Start Building Intelligent Integrations</h2>
        <p className="muted section-copy">Move from requirement parsing to deployment-ready integration workflows in minutes.</p>
        <div className="toolbar">
          <Link to="/upload" className="hero-btn hero-btn-primary">
            Start Demo
          </Link>
          <Link to="/config" className="hero-btn">
            Build Config
          </Link>
        </div>
      </section>

      <footer className="home-footer">
        <div>
          <div className="home-brand">FinSpark</div>
          <div className="muted">AI orchestration platform for enterprise integrations.</div>
        </div>
        <div className="home-footer-links muted">
          <a href="#solution">Features</a>
          <a href="#security">Security</a>
          <a href="#impact">Impact</a>
          <Link to="/registry">Architecture</Link>
        </div>
      </footer>
    </div>
  );
}
