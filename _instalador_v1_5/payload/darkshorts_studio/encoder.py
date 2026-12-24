"""DarkShorts H.264 encoding policy. GPU detection is an actual encoding test.

The input/filter graph remains unchanged. All new output paths are temporary
files owned by the caller. No driver installation or external service.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

ENCODERS = {'nvidia': 'h264_nvenc', 'amd': 'h264_amf', 'intel': 'h264_qsv', 'cpu': 'libx264'}
MODES = ('auto', *ENCODERS)
LABELS = {'auto': 'Automático', 'nvidia': 'NVIDIA NVENC', 'amd': 'AMD AMF',
          'intel': 'Intel Quick Sync', 'cpu': 'CPU (libx264)'}


def validate_mode(value):
    if value not in MODES:
        raise ValueError('Encoder inválido')
    return value


def encoder_args(mode, quality):
    """Quality values are approximate across encoder families, not equivalent."""
    q = str(int(quality))
    opts = {
        'cpu': ['-threads', '4', '-preset', 'fast', '-crf', q, '-pix_fmt', 'yuv420p'],
        'nvidia': ['-preset', 'p4', '-rc', 'vbr', '-cq', q, '-b:v', '0', '-pix_fmt', 'yuv420p'],
        'amd': ['-quality', 'balanced', '-rc', 'cqp', '-qp_i', q, '-qp_p', q, '-pix_fmt', 'nv12'],
        'intel': ['-preset', 'medium', '-global_quality', q, '-pix_fmt', 'nv12'],
    }
    return ['-c:v', ENCODERS[mode], *opts[mode]]


def run_command(cmd, cwd=None):
    subprocess.run(cmd, cwd=cwd, check=True)


def log_line(message):
    print(message, flush=True)


class EncoderSession:
    """Per invocation: cache probes and avoid reusing an encoder that failed."""
    def __init__(self, preference='auto', ffmpeg=None, log=log_line):
        self.preference = validate_mode(preference)
        self.ffmpeg = ffmpeg or shutil.which('ffmpeg')
        if not self.ffmpeg:
            raise ValueError('FFmpeg não encontrado no PATH')
        self.log = log
        self._listed = None
        self._probes = {}
        self._failed = set()

    def listed(self):
        if self._listed is None:
            proc = subprocess.run([self.ffmpeg, '-hide_banner', '-encoders'], capture_output=True,
                                  text=True, encoding='utf-8', errors='replace', timeout=12, check=True)
            self._listed = set(re.findall(r'^\s*V[A-Z.]{5}\s+(\S+)', proc.stdout, flags=re.M))
        return self._listed

    def probe(self, mode):
        if mode in self._probes:
            return self._probes[mode]
        result = dict(mode=mode, label=LABELS[mode], encoder=ENCODERS[mode], available=False,
                      listed=False, reason='', tests=[])
        try:
            result['listed'] = ENCODERS[mode] in self.listed()
            if not result['listed']:
                result['reason'] = 'Encoder não incluído neste FFmpeg.'
            else:
                for size in ('1920x1080', '1080x1920'):
                    tic = time.monotonic()
                    proc = subprocess.run(
                        [self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
                         '-f', 'lavfi', '-i', 'testsrc2=size='+size+':rate=30',
                         '-frames:v', '8', '-an', *encoder_args(mode, 20), '-f', 'null', '-'],
                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
                    result['tests'].append({'resolution':size,'seconds':round(time.monotonic()-tic,3),
                                            'ok':proc.returncode==0})
                    if proc.returncode:
                        result['reason'] = (proc.stderr.strip() or 'Falha no teste de codificação.')[-1000:]
                        break
                else:
                    result.update(available=True, reason='Codificação H.264 testada nas duas resoluções.')
        except (OSError, subprocess.SubprocessError) as exc:
            result['reason'] = str(exc)[-1000:]
        self._probes[mode] = result
        return result

    def choose(self):
        order = ('nvidia','amd','intel','cpu') if self.preference=='auto' else (
            ('cpu',) if self.preference=='cpu' else (self.preference,'cpu'))
        for mode in order:
            if mode in self._failed:
                continue
            if self.probe(mode)['available']:
                return mode
        raise RuntimeError('Nenhum encoder H.264 utilizável: '+self.probe('cpu')['reason'])

    def render(self, cmd, quality=20, cwd=None, runner=run_command):
        """Insert the selected output encoder before the final filename.

        Caller supplies an FFmpeg command with no video codec/quality arguments
        and a unique, absolute (or cwd-relative) .partial.mp4 destination.
        Retry on encoder failure once with CPU. No retry on interruption.
        """
        output = Path(cmd[-1])
        if not output.is_absolute() and cwd:
            output = Path(cwd)/output
        if not output.name.endswith('.partial.mp4') or output.exists():
            raise ValueError('Destino temporário novo obrigatório (.partial.mp4)')
        mode = self.choose()
        initial = mode
        requested = self.preference
        fallback_reason = None
        if requested not in ('auto','cpu') and mode!=requested:
            fallback_reason = ('GPU solicitada falhou nesta execução; CPU selecionada.' if requested in self._failed else 'GPU solicitada indisponível: '+self.probe(requested)['reason'])
        if requested=='auto' and mode=='cpu':
            fallback_reason = 'Nenhum encoder de GPU utilizável; CPU selecionada.'
        if fallback_reason:
            self.log('[Encoder] '+fallback_reason)
        attempts = []
        started = time.monotonic()
        while True:
            self.log('[Encoder] '+LABELS[mode]+' / '+ENCODERS[mode]+' | solicitado: '+requested)
            tic = time.monotonic()
            try:
                runner([*cmd[:-1], *encoder_args(mode, quality), cmd[-1]], cwd=cwd)
                if not output.is_file() or output.stat().st_size==0:
                    raise subprocess.CalledProcessError(1, ENCODERS[mode])
                attempts.append({'encoder':ENCODERS[mode],'status':'ok','seconds':round(time.monotonic()-tic,3)})
                result={'requested':requested,'selected':ENCODERS[mode],'initial':ENCODERS[initial],
                        'fallback':fallback_reason is not None,'fallback_reason':fallback_reason,
                        'seconds':round(time.monotonic()-started,3),'attempts':attempts}
                self.log('[Encoder] Concluído: '+ENCODERS[mode]+' em '+str(result['seconds'])+' s')
                return result
            except subprocess.CalledProcessError as exc:
                output.unlink(missing_ok=True)
                attempts.append({'encoder':ENCODERS[mode],'status':'failed','seconds':round(time.monotonic()-tic,3)})
                if mode=='cpu':
                    raise
                self._failed.add(mode)
                fallback_reason = f'{ENCODERS[mode]} falhou (código {exc.returncode}); nova tentativa pela CPU.'
                self.log('[Encoder] '+fallback_reason)
                if not self.probe('cpu')['available']:
                    raise RuntimeError('Fallback CPU indisponível: '+self.probe('cpu')['reason']) from exc
                mode = 'cpu'
            except BaseException:
                output.unlink(missing_ok=True)
                raise


def diagnose():
    session = EncoderSession()
    rows = [session.probe(mode) for mode in ENCODERS]
    recommended = next((r['encoder'] for r in rows if r['available']), None)
    return {'encoders':rows,'recommended':recommended,'logical_cpus':os.cpu_count(),
            'ffmpeg':session.ffmpeg}


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(diagnose(),ensure_ascii=False,indent=2))
