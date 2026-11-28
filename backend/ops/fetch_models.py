"""Downloads the face-match model files at image build time and verifies their SHA-256.
A failed download or bad checksum installs nothing and never fails the build.
YuNet (MIT) and SFace (Apache 2.0) from the OpenCV Zoo. Never runs at container start."""
import hashlib,sys,urllib.request
from pathlib import Path
BASE='https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/'
FILES={'face_detection_yunet/face_detection_yunet_2023mar.onnx':'8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4',
       'face_recognition_sface/face_recognition_sface_2021dec.onnx':'0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'}
if __name__=='__main__':
    target=Path(sys.argv[1] if len(sys.argv)>1 else 'models');target.mkdir(parents=True,exist_ok=True)
    for path,digest in FILES.items():
        out=target/Path(path).name
        if out.is_file() and hashlib.sha256(out.read_bytes()).hexdigest()==digest:continue
        try:data=urllib.request.urlopen(BASE+path,timeout=120).read()
        except OSError as ex:
            # Never fail the image build: face check stays off ("Models missing" in Settings).
            print('WARNING: could not download',path,'-',type(ex).__name__);continue
        if hashlib.sha256(data).hexdigest()!=digest:
            print('WARNING: checksum mismatch for',path,'- not installed');continue
        out.write_bytes(data);print('Installed',out.name)
