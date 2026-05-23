from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.app.agent.service import AssessmentService
from backend.app.models.schemas import AssessmentCreate, ClarificationCreate, ContactRequestCreate


router = APIRouter(prefix="/api")


def get_service(request: Request) -> AssessmentService:
    return AssessmentService(request.app.state.session_factory)


@router.post("/assessments")
def create_assessment(payload: AssessmentCreate, service: AssessmentService = Depends(get_service)):
    try:
        return service.submit_assessment(payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/assessments/{assessment_id}/clarifications")
def clarify_assessment(assessment_id: int, payload: ClarificationCreate, service: AssessmentService = Depends(get_service)):
    try:
        return service.submit_clarification(assessment_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: int, service: AssessmentService = Depends(get_service)):
    try:
        return service.get_assessment(assessment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/assessments")
def list_assessments(patient_id: str, service: AssessmentService = Depends(get_service)):
    return service.list_assessments(patient_id)


@router.post("/assessments/{assessment_id}/contact-requests")
def create_contact_request(
    assessment_id: int,
    payload: ContactRequestCreate,
    service: AssessmentService = Depends(get_service),
):
    try:
        return service.create_contact_request(assessment_id, payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/assessments/{assessment_id}/close")
def close_assessment(assessment_id: int, service: AssessmentService = Depends(get_service)):
    try:
        return service.close_assessment(assessment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
