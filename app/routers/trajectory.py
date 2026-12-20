from fastapi import APIRouter, HTTPException, Query

from verifyai.scenario import Scenario, simulate
from app.utils import benchmark_history as history
from verifyai.regression import Baseline, compare
from verifyai.benchmark import Benchmark, benchmark
from verifyai.trajectory import Trajectory, evaluate_trajectory

router = APIRouter()


@router.post("/trajectory/evaluate", tags=["Trajectory"])
def evaluate(trace: Trajectory):
    return evaluate_trajectory(trace)


@router.post("/trajectory/benchmark", tags=["Trajectory"])
def evaluate_runs(request: Benchmark):
    return benchmark(request)


@router.post("/trajectory/history", tags=["Trajectory"], status_code=201)
def record(request: Benchmark, suite: str = Query(..., min_length=1, max_length=100)):
    if not suite.strip():
        raise HTTPException(422, "Suite name is required")
    return history.save(suite.strip(), benchmark(request), request)


@router.get("/trajectory/history", tags=["Trajectory"])
def list_reports(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    return history.recent(limit, offset)


def load_report(key):
    report = history.get(key)
    if report is None:
        raise HTTPException(404, "Unknown benchmark report")
    return report


@router.get("/trajectory/history/{key}", tags=["Trajectory"])
def read_report(key: str, baseline: str = None):
    report = load_report(key)
    if baseline:
        previous = load_report(baseline)
        if previous["suite"] != report["suite"] or key == baseline:
            raise HTTPException(422, "Select another report from the same suite")
        try:
            report["comparison"] = compare(report, Baseline(**previous))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return report


@router.post("/trajectory/simulate", tags=["Trajectory"])
def run_scenario(request: Scenario):
    try:
        return simulate(request)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
