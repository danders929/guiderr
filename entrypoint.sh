#!/bin/sh

# Create a clean, reliable custom configuration template file
cat << EOF > /etc/lighttpd/lighttpd.conf
server.modules = ( "mod_access", "mod_accesslog" )
server.document-root = "/var/www/localhost/htdocs"
server.port = 9191
server.bind = "0.0.0.0"
index-file.names = ( "index.html" )
mimetype.assign = (
  ".xml" => "text/xml",
  ".m3u" => "audio/x-mpegurl",
  ".html" => "text/html",
  ".txt" => "text/plain"
)
EOF

# Ensure permissions are correct across the root directory
mkdir -p /var/www/localhost/htdocs
chmod -R 755 /var/www/localhost

# Start Lighttpd web server in the background
lighttpd -f /etc/lighttpd/lighttpd.conf &

# Background loop to run the script every 30 minutes
while true; do
    python3 /app/app.py
    
    # Calculate seconds until the next 30-minute interval
    MINUTES=$(date +%-M)
    SECONDS_PAST=$(date +%-S)
    
    if [ "$MINUTES" -lt 30 ]; then
        SLEEP_MINS=$((30 - MINUTES))
    else
        SLEEP_MINS=$((60 - MINUTES))
    fi
    
    SLEEP_SECS=$(( (SLEEP_MINS * 60) - SECONST_PAST ))
    echo "Sleeping for $SLEEP_SECS seconds until next interval..."
    sleep $SLEEP_SECS
done