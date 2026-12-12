# FaceNet inference source

Source: https://github.com/timesler/facenet-pytorch
Version: official facenet-pytorch 2.6.0 wheel from PyPI.
Upstream MIT license is preserved in FACENET-LICENSE.md.

The source is extracted by scripts/prepare_assets.py, with the original wheel retained
under downloads/. It is vendored rather than installed because upstream's dependency
metadata restricts PyTorch to 2.2 and Pillow to 10.2. The application uses a newer,
independently locked and smoke-tested CPU stack without incompatible pip metadata.

The following small, explicit adaptations are applied reproducibly:
- The package initializer exposes only MTCNN and InceptionResnetV1.
- MTCNN constructs networks without implicit weight loading. The application loads
  each official local state dictionary with weights_only=True.
- Remaining explicit subnet weight loads use map_location="cpu", weights_only=True.
- The InceptionResnetV1 network-download helper raises a clear error. The application
  instantiates pretrained=None and loads the local VGGFace2 checkpoint itself.
- No neural-network layers or inference algorithms have been changed.

The original wheel has SHA-256:
ecb82b27beb226d106f2219efe8f829b01b87a8595badd01545679bdb9f19cca

Model sources and local SHA-256 checksums are recorded in models/manifest.json.
The checkpoint hash is captured on initial HTTPS download (not an independently
published upstream signature); subsequent startup checks detect local corruption.
