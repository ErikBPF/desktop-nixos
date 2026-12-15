# The loader searches this directory before the host NVIDIA driver.
shopt -s nullglob dotglob
libs=(lib/*)
if (( ${#libs[@]} != 3 )); then
  echo "Expected exactly the three pinned CUDA libraries" >&2
  exit 1
fi
for file in "${libs[@]}"; do
  [[ -f "$file" && ! -L "$file" ]]
done
sha256sum --check <<'LIBS'
26968c2e6912871244d0d90df0dfb71a1343011e128553ab6cbde73f876a3c29  lib/libcublasLt.so.13
3768b4bc18ed40d2c88a84505721fe13a12a0e33276db172066166653efb4a76  lib/libcublas.so.13
778df7779c28e74c9b03d2a7bf97badbd520fed5ac4b6a292a0dda1afb6ec749  lib/libcudart.so.13
LIBS
