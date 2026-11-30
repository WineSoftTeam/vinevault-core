import uvicorn
import os
from dotenv import load_dotenv
from app.core.observability import configure_logging

# Cargar variables de entorno desde .env
load_dotenv()

if __name__ == "__main__":
    configure_logging()
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,  # Solo en desarrollo
        access_log=False,
        log_config=None,
    )
