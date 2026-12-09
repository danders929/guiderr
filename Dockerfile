FROM alpine:3.18

# Install Python3 and Lighttpd
RUN apk add --no-cache python3 lighttpd bash

WORKDIR /app

# Copy scripts and make entrypoint executable
COPY app.py .
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

# Expose port 9191 for Jellyfin
EXPOSE 9191

CMD ["./entrypoint.sh"]
