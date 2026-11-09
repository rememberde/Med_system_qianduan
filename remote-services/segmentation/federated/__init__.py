"""Flower-based federated learning adapters for VGDoNet.

The federated code intentionally lives outside the existing model and
centralized training modules.  Importing this package should not start a
training job or initialize CUDA.
"""
