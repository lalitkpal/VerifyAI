from fastapi import APIRouter

from verifyai.benchmark import Benchmark, benchmark
from verifyai.trajectory import Trajectory, evaluate_trajectory

router = APIRouter()


@router.post("/trajectory/evaluate", tags=["Trajectory"])
def evaluate(trace: Trajectory):
    return evaluate_trajectory(trace)


@router.post("/trajectory/benchmark", tags=["Trajectory"])
def evaluate_runs(request: Benchmark):
    return benchmark(request)
