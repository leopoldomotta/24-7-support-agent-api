from fastapi import FastAPI, HTTPException

from app.agent_service import AgentService
from app.config import get_settings
from app.knowledge_loader import KnowledgeLoadError
from app.schemas import ServiceRequest, ServiceResponse

settings = get_settings()
app = FastAPI(title=settings.app_name, version="1.0.0")
agent_service = AgentService(settings)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/service", response_model=ServiceResponse)
async def service(request: ServiceRequest) -> ServiceResponse:
    try:
        return await agent_service.handle_request(request)
    except KnowledgeLoadError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="The AI service request failed") from exc
