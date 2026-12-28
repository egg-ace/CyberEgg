FROM python:3.12-slim
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY main.py .
ENV DATA_DIR=/data PORT=8080
USER 10001:10001
EXPOSE 8080
CMD ["python", "-u", "main.py"]
