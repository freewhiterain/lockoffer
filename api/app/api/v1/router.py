from fastapi import APIRouter

from app.api.v1.applications import router as applications_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.interview_media import router as interview_media_router
from app.api.v1.interviews import router as interviews_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.library import router as library_router
from app.api.v1.memory import router as memory_router
from app.api.v1.offers import router as offers_router
from app.api.v1.resume_ai import router as resume_ai_router
from app.api.v1.resumes import router as resumes_router
from app.api.v1.review_queue import router as review_queue_router
from app.api.v1.reviews import router as reviews_router
from app.api.v1.schedules import router as schedules_router
from app.api.v1.search import router as search_router
from app.api.v1.settings import router as settings_router
from app.api.v1.speech import router as speech_router
from app.api.v1.sprint import router as sprint_router

api_v1_router = APIRouter()
api_v1_router.include_router(applications_router, prefix="/applications", tags=["applications"])
api_v1_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_v1_router.include_router(chat_router, prefix="/chat", tags=["chat"])
api_v1_router.include_router(dashboard_router, prefix="/dashboard", tags=["dashboard"])
api_v1_router.include_router(memory_router, prefix="/memory", tags=["memory"])
api_v1_router.include_router(review_queue_router, prefix="/memory", tags=["memory"])
api_v1_router.include_router(offers_router, prefix="/offers", tags=["offers"])
api_v1_router.include_router(jobs_router, prefix="/jobs", tags=["jobs"])
api_v1_router.include_router(library_router, prefix="/library", tags=["library"])
api_v1_router.include_router(interviews_router, prefix="/interviews", tags=["interviews"])
api_v1_router.include_router(interview_media_router, prefix="/interviews", tags=["interviews"])
api_v1_router.include_router(schedules_router, prefix="/schedules", tags=["schedules"])
api_v1_router.include_router(search_router, prefix="/search", tags=["search"])
api_v1_router.include_router(settings_router, prefix="/settings", tags=["settings"])
api_v1_router.include_router(speech_router, prefix="/speech", tags=["speech"])
api_v1_router.include_router(sprint_router, prefix="/sprint", tags=["sprint"])
api_v1_router.include_router(resumes_router, prefix="/resumes", tags=["resumes"])
api_v1_router.include_router(resume_ai_router, prefix="/resumes", tags=["resume-ai"])
api_v1_router.include_router(reviews_router, prefix="/reviews", tags=["reviews"])
