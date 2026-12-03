import cv2
import json
import os
import subprocess
import sys

# ============================================================================
#  write_crop.py (v1.11) - renderiza o corte 9:16 seguindo a trajetoria
#
#  Ate a v1.10 este script so escrevia um arquivo de filtro para o ffmpeg
#  (posicoes fixas por trecho -> enquadramento "teleportava"). Agora ele E'
#  o renderizador: le a trajetoria por frame gerada pelo detect_face.py,
#  recorta cada frame na posicao exata (movimento suave de camera), sobe para
#  1080x1920 com o melhor filtro de escala (Lanczos) e entrega os frames ao
#  ffmpeg, que codifica em qualidade alta (x264 preset slow, CRF 18) e junta
#  o audio do trecho. Chamado pelo no 'corta-video' do fluxo n8n:
#
#    write_crop.py <video> <positions.json> <saida.mp4> <inicio_s> <fim_s>
#
#  IMPORTANTE (bug do n8n 2.x no Windows): stdout invisivel; o andamento fica
#  no progress_<id>.txt e o resultado e' o proprio arquivo de saida + exit 0.
# ============================================================================


def erro(msg, code=1):
    sys.stderr.write("ERRO write_crop: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 6:
    erro("faltam argumentos (video, positions.json, saida.mp4, inicio, fim). "
         "Este script e' chamado pelo fluxo n8n.")

video_path = sys.argv[1]
positions_path = sys.argv[2]
out_path = sys.argv[3]
start_seconds = float(sys.argv[4])
end_seconds = float(sys.argv[5])

if not os.path.exists(video_path):
    erro("video nao encontrado: " + video_path + " -- o download (baixa-video) provavelmente falhou.")
if not os.path.exists(positions_path):
    erro("trajetoria nao encontrada: " + positions_path + " -- o no' detectar-pessoa nao rodou ou falhou.")

base_dir = os.path.dirname(video_path)
video_name = os.path.splitext(os.path.basename(video_path))[0].replace('video_', '')
progress_path = os.path.join(base_dir, f'progress_{video_name}.txt')


def progresso(txt):
    try:
        with open(progress_path, 'w') as f:
            f.write(txt + "\n")
    except OSError:
        pass


with open(positions_path, 'r') as f:
    traj = json.load(f)
if not isinstance(traj, dict) or traj.get('formato') != 'trajetoria-v2' or not traj.get('xs'):
    erro("formato de trajetoria invalido em " + positions_path + " -- os scripts "
         "detect_face.py e write_crop.py precisam ser da MESMA versao do pacote; "
         "rode o instalador desta versao para atualizar os dois.")
xs = traj['xs']

meta_path = positions_path.replace('positions_', 'meta_').replace('.json', '_meta.json')
try:
    with open(meta_path, 'r') as f:
        meta = json.load(f)
    crop_w = int(meta['crop_w'])
    frame_h = int(meta['frame_h'])
except (OSError, ValueError, KeyError):
    erro("meta nao encontrado/invalido: " + meta_path + " -- rode o no' detectar-pessoa de novo.")

cap = cv2.VideoCapture(video_path)
if not cap.isOpened():
    erro("nao consegui abrir o video: " + video_path + " -- arquivo corrompido ou incompleto.")
fps = cap.get(cv2.CAP_PROP_FPS)
if not fps or fps <= 0 or fps > 240:
    fps = float(traj.get('fps') or 30.0)
frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
n_frames = int(round((end_seconds - start_seconds) * fps))
if n_frames <= 0:
    cap.release()
    erro("trecho vazio (inicio " + str(start_seconds) + "s, fim " + str(end_seconds) + "s).")

class Leitor:
    """Clutch Studio Etapa 6: lê os quadros do vídeo numa thread (o OpenCV solta o GIL ao decodificar),
    então decodificar o próximo e montar o atual acontecem ao mesmo tempo."""
    def __init__(self, cap, n):
        import queue
        import threading
        self.fila = queue.Queue(maxsize=24)
        self.t = threading.Thread(target=self._rodar, args=(cap, n), daemon=True)
        self.t.start()

    def _rodar(self, cap, n):
        for _ in range(n):
            ok, fr = cap.read()
            if not ok:
                break
            self.fila.put(fr)
        self.fila.put(None)

    def read(self):
        fr = self.fila.get()
        return (fr is not None), fr


class Escritor:
    """Clutch Studio Etapa 6: escreve no ffmpeg numa thread própria — enquanto o ffmpeg codifica um
    quadro, o Python já lê e monta o próximo (antes um esperava o outro)."""
    def __init__(self, destino):
        import queue
        import threading
        self.destino, self.fila, self.falhou = destino, queue.Queue(maxsize=16), False
        self.t = threading.Thread(target=self._rodar, daemon=True)
        self.t.start()

    def _rodar(self):
        while True:
            b = self.fila.get()
            if b is None:
                return
            if self.falhou:
                continue
            try:
                self.destino.write(b)
            except (BrokenPipeError, OSError):
                self.falhou = True

    def escrever(self, b):
        if self.falhou:
            raise BrokenPipeError("ffmpeg fechou")
        self.fila.put(b)

    def fechar(self):
        self.fila.put(None)
        self.t.join()


# ffmpeg recebe os frames prontos pelo stdin (rawvideo) e poe o audio do
# trecho junto. stderr do ffmpeg vai para arquivo (evita travamento de pipe
# cheio e da' diagnostico se falhar).
fps_txt = str(int(fps)) if abs(fps - round(fps)) < 1e-6 else repr(fps)
ffmpeg_err_path = os.path.join(base_dir, f'ffmpeg_err_{video_name}.txt')
cmd = ['ffmpeg', '-y', '-v', 'error',
       # Clutch Studio Etapa 6: quadros já em yuv420p (convertidos no OpenCV, metade dos bytes no cano) e o
       # áudio PULANDO direto para o trecho (-ss na entrada; o atrim lia desde o começo do vídeo)
       '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', '1080x1920', '-r', fps_txt,
       '-i', 'pipe:0', '-ss', str(start_seconds), '-t', str(end_seconds - start_seconds), '-i', video_path,
       '-map', '0:v', '-map', '1:a?',
       '-af', 'asetpts=PTS-STARTPTS',
       *(['-vf', os.environ['GAMECLIP_VF']] if os.environ.get('GAMECLIP_VF') else []),
       *(os.environ.get('GAMECLIP_VCODEC') or '-c:v libx264 -preset slow -crf 18').split(), '-pix_fmt', 'yuv420p',
       '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', '-shortest',
       out_path]
try:
    err_file = open(ffmpeg_err_path, 'w')
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_file,
                            bufsize=10 ** 7)
except FileNotFoundError:
    cap.release()
    erro("ffmpeg nao encontrado no PATH -- rode o instalador (ele instala o ffmpeg) "
         "e abra o n8n pelo atalho 'Iniciar n8n - Cortes'.")

escritor = Escritor(proc.stdin)
progresso("renderizando 0/" + str(n_frames) + " frames...")
cap.set(cv2.CAP_PROP_POS_MSEC, start_seconds * 1000)
leitor = Leitor(cap, n_frames)
ultimo = len(xs) - 1
f = 0
falha_pipe = False
while f < n_frames:
    ret, frame = leitor.read()
    if not ret:
        break
    x = xs[min(f, ultimo)]
    recorte = frame[:, x:x + crop_w]
    res = cv2.resize(recorte, (1080, 1920), interpolation=cv2.INTER_LANCZOS4)
    try:
        escritor.escrever(cv2.cvtColor(res, cv2.COLOR_BGR2YUV_I420).tobytes())
    except (BrokenPipeError, OSError):
        falha_pipe = True
        break
    f += 1
    if f % 150 == 0:
        progresso("renderizando " + str(f) + "/" + str(n_frames) + " frames...")
cap.release()
escritor.fechar()
falha_pipe = falha_pipe or escritor.falhou
try:
    proc.stdin.close()
except OSError:
    pass
proc.wait()
err_file.close()

if falha_pipe or proc.returncode != 0:
    detalhe = ""
    try:
        with open(ffmpeg_err_path, 'r', errors='replace') as ef:
            linhas = [l.strip() for l in ef.readlines() if l.strip()]
        if linhas:
            detalhe = " Detalhe do ffmpeg: " + linhas[-1]
    except OSError:
        pass
    erro("o ffmpeg falhou ao codificar o corte (exit " + str(proc.returncode) + ")." + detalhe)

if f == 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
    erro("nenhum frame renderizado ou saida vazia -- o trecho pode estar fora da "
         "duracao do video; confira inicio/fim do clipe.")

try:
    os.remove(ffmpeg_err_path)
except OSError:
    pass

progresso("corte pronto: " + os.path.basename(out_path) + " (" + str(f) + " frames)")
print(f"CORTE_OK - {f} frames em {os.path.basename(out_path)}")
