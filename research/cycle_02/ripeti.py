"""Esegue l'intero secondo ciclo in locale. Non richiede chiavi né invia ordini."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

def run(root,output):
    src=Path(__file__).resolve().parent
    root=root.resolve()
    output=output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Usare una cartella di destinazione vuota per conservare i risultati precedenti.')
    output.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    for f in ('gruppi.json','nuovi.json','minuti.json'):
        if (root/f).read_bytes()!=(src/f).read_bytes():
            raise ValueError(f'Elenco strumenti differente dal codice di ricerca in {f}')
    subprocess.run([sys.executable,'-W','error','-m','unittest','discover','-v'],cwd=src,env=env,check=True)
    for name in ['modelli','ciclo','audit2','eventi','tsla','esecuzioni','riesame']:
        print('Calcolo',name,flush=True)
        subprocess.run([sys.executable,'-W','error',str(src/(name+'.py')),'--root',str(root),'--output',str(output)],cwd=src,env=env,check=True)
    print('Controlli e calcoli completati.')

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--root',type=Path,required=True)
    a.add_argument('--output',type=Path,required=True)
    args=a.parse_args()
    run(args.root,args.output)
