const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const readline = require("node:readline");
const { createWorker, PSM } = require("tesseract.js");
async function main() {
  const options = {cachePath:path.join(os.tmpdir(),"handiup-ocr-models")};
  fs.mkdirSync(options.cachePath,{recursive:true});
  if (fs.existsSync(path.join(options.cachePath,"kor.traineddata.gz"))) options.langPath=options.cachePath;
  const worker = await createWorker("kor",1,options);
  try {
    await worker.setParameters({tessedit_pageseg_mode:PSM.SPARSE_TEXT});
    for await (const id of readline.createInterface({input:process.stdin})) {
      if (!/^[a-zA-Z0-9_-]{11}$/.test(id)) continue;
      try {
        const {data}=await worker.recognize(path.join(__dirname,"thumbs",id+".jpg"));
        process.stdout.write(JSON.stringify({id,text:data.text})+"\n");
      } catch (e) { console.error(id,e.message); }
    }
  } finally { await worker.terminate(); }
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
