import yaml
from sqlalchemy.orm import Session

from core.database import SessionLocal
from models.all_models import ConfigSnapshot, SimulationRun
from services.simulation.test_runner import run_tests
from tasks.celery_app import celery_app


def execute_simulation(simulation_id: int):
    db: Session = SessionLocal()
    try:
        sim = db.query(SimulationRun).filter(SimulationRun.id == simulation_id).first()
        if not sim:
            return
        snap = (
            db.query(ConfigSnapshot)
            .filter(ConfigSnapshot.config_id == sim.config_id)
            .order_by(ConfigSnapshot.version_number.desc())
            .first()
        )
        if not snap:
            sim.status = "failed"
            sim.results_json = {"error": "No snapshot found for config"}
            sim.pass_count = 0
            sim.fail_count = 1
            db.commit()
            return
        parsed = yaml.safe_load(snap.config_yaml)
        result = run_tests(parsed)
        sim.status = "success" if result["fail_count"] == 0 else "failed"
        sim.results_json = result
        sim.pass_count = result["pass_count"]
        sim.fail_count = result["fail_count"]
        db.commit()
    except Exception as exc:
        sim = db.query(SimulationRun).filter(SimulationRun.id == simulation_id).first()
        if sim:
            sim.status = "failed"
            sim.results_json = {"error": str(exc)}
            sim.pass_count = 0
            sim.fail_count = 1
            db.commit()
    finally:
        db.close()


@celery_app.task
def run_simulation_task(simulation_id: int):
    execute_simulation(simulation_id)
