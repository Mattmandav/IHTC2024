#!/bin/bash
#SBATCH -J STORMed_off
#SBATCH -c 4
#SBATCH --array=1-20
#SBATCH --mail-user=m.davison2@lancaster.ac.uk
#SBATCH --mail-type=end
#SBATCH -o ../output_ihtc_R2_sa/%A_%a.out
#SBATCH --exclude=blackett


DIRECTORY='./data/solutions/run'$SLURM_ARRAY_TASK_ID
if [ ! -d $DIRECTORY ]; then
  mkdir $DIRECTORY
fi

srun --cpus-per-task=$SLURM_CPUS_PER_TASK uv run ~/IHTC2024_R2/run_public.py $DIRECTORY