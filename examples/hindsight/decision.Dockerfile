# prepare-decision.ps1 verifies this existing local image before building.
# Keep its vLLM, PyTorch, and CUDA dependencies unchanged.
FROM ai-vllm-runtime:0.1
COPY serving /opt/hindsight-decision
RUN /usr/bin/python3 -m pip install --no-deps --no-build-isolation /opt/hindsight-decision
COPY decision_readout_check.py /opt/decision_readout_check.py
RUN /usr/bin/python3 /opt/decision_readout_check.py
ENTRYPOINT ["hindsight-decision-serve"]
CMD []
