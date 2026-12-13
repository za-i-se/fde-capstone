# ADR 0001: Python 3.12, FastAPI and Pydantic for the whole prototype

- Status: Accepted (2026-12-12)
- Requirements: ING-11, API-01, FRD-01, RUB-22

## Context

The prototype needs a classical ML model, an HTTP API with input validation, file parsers for six source formats and LLM tooling. One person builds it in one week and must be able to explain every part.

## Options considered

1. **Python + FastAPI + Pydantic.** One language for ML (scikit-learn), parsing and the API. Pydantic models serve as both the API validation layer and the common event and document models.
2. **Node.js (Express or Fastify).** Good for the API and console, weak for classical ML; the model would need a second runtime.
3. **Go.** Best raw latency for the scoring path, but few ML and LLM libraries and slower to write in a week.

## Decision

Python 3.12 with FastAPI and Pydantic v2. Tooling: uv (dependencies, lock file), pytest, ruff (lint, format, bandit security rules).

## Trade-offs

- Python is a poor fit for the production target of 10,000 TPS with scoring under 100 ms (P99). The production design isolates the scoring path so that it can be scaled out or rewritten without touching the copilot (see ADR 0002 and the scaling strategy, LOAD-06).
- uv is newer than pip. Its lock file gives reproducible installs in CI and in the image, which is worth the unfamiliarity.

## Where in the code

- [pyproject.toml](../../pyproject.toml): Python version, dependencies, pytest and ruff settings
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): the FastAPI application
- [src/riskcopilot/models.py](../../src/riskcopilot/models.py): Pydantic models shared by ingestion, the stream and the worker
- [src/riskcopilot/config.py](../../src/riskcopilot/config.py): settings read from the environment (pydantic-settings)
- [tests/test_health.py](../../tests/test_health.py): test of the API's health endpoint
