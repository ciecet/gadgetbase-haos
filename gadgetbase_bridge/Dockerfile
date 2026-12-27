FROM python:3.13-alpine
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY bridge.py /
CMD ["python3", "-u", "/bridge.py"]
