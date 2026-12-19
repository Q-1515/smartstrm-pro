FROM cp0204/smartstrm:v0.5.3

ENV TELEMETRY=false

COPY SmartStrm.patched /app/SmartStrm
RUN chmod +x /app/SmartStrm
