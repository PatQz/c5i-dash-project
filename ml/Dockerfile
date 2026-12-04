# Trainer: corre el pipeline de entrenamiento bajo demanda (make train).
# El contexto de build es la raíz del proyecto (ver docker-compose.yml).
FROM python:3.10-slim
WORKDIR /app
COPY ml/requirements.txt ./ml/requirements.txt
RUN pip install --no-cache-dir -r ml/requirements.txt
COPY ml/ ./ml/
CMD ["python", "-m", "ml.modeling.train_all"]
