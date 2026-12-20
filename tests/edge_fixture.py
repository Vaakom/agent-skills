"""Emit an indexed six-second synthetic MP4 with known audio and video PTS."""
import io
import sys
import av
import numpy as np


def fixture():
    buf = io.BytesIO()
    with av.open(buf, 'w', format='mp4') as output:
        video = output.add_stream('libx264', rate=20)
        video.width, video.height = 320, 180
        video.pix_fmt = 'yuv420p'
        audio = output.add_stream('aac', rate=48000)
        audio.layout = 'mono'
        for i in range(120):
            pixels = np.zeros((180,320,3), dtype=np.uint8)
            pixels[:,:,0 if i<55 else 2] = 255
            frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
            frame.pts = i
            output.mux(video.encode(frame))
            hz = 660 if 22<=i<28 or 92<=i<98 else 440
            signal = .8*np.sin(2*np.pi*hz*np.arange(2400)/48000)
            block = av.AudioFrame.from_ndarray(signal.astype('float32')[None,:], format='flt', layout='mono')
            block.sample_rate = 48000
            block.pts = i*2400
            output.mux(audio.encode(block))
        output.mux(video.encode())
        output.mux(audio.encode())
    return buf.getvalue()


if __name__ == '__main__':
    sys.stdout.buffer.write(fixture())
