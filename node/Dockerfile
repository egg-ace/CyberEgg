FROM node:24-slim
WORKDIR /app
RUN mkdir /data && chown node:node /data
COPY main.js .
ENV PORT=8080 DATA_DIR=/data
USER node
EXPOSE 8080
CMD ["node","main.js"]
