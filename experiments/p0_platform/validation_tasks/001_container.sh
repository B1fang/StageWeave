#!/bin/bash
set -eu
timeout 100 srun --exact -n1 -c4 --mem=4G --gres=none singularity exec --cleanenv /public/software/apps/sag-tool/matsoft/abacus/abacus.sif bash -c '
  echo "PATH=$PATH"; command -v abacus; command -v mpirun; command -v python3
  ls / /opt /usr/local /root
  find /opt /usr/local /root -maxdepth 4 \( -iname "*abacus*" -o -iname "*.upf" -o -iname "*pseudo*" -o -iname "*deepmd*" -o -iname "*torch*" \) 2>/dev/null | head -100
  abacus --version 2>&1 | head -20
' > abacus_container.txt 2>&1
