from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.resume_ai import router as resume_ai_router
from app.api.v1.resumes import router as resumes_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_v1_router.include_router(dashboard_router, prefix="/dashboard", tags=["dashboard"])
api_v1_router.include_router(resumes_router, prefix="/resumes", tags=["resumes"])
api_v1_router.include_router(resume_ai_router, prefix="/resumes", tags=["resume-ai"])
