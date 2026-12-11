import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { fileURLToPath } from 'node:url';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join, relative } from 'node:path';
function releaseManifest(){
  const output=join(here,'../dist/director');
  const sha256:Record<string,string>={};
  const walk=(directory:string)=>{
    for(const entry of readdirSync(directory,{withFileTypes:true})){
      const path=join(directory,entry.name);
      if(entry.isDirectory())walk(path);
      else if(entry.name!=='release-manifest.json')sha256[relative(output,path).replaceAll('\\','/')]=createHash('sha256').update(readFileSync(path)).digest('hex');
    }
  };
  walk(output);
  writeFileSync(join(output,'release-manifest.json'),JSON.stringify({version:1,sha256},null,2)+'\n');
}
const here = fileURLToPath(new URL('.', import.meta.url));
export default defineConfig({base:'/director/',plugins:[react(),tailwindcss(),{name:'director-license',apply:'build',closeBundle:releaseManifest,generateBundle(){this.emitFile({type:'asset',fileName:'LICENSE',source:readFileSync(here+'../vendor/3d-director-desk/LICENSE','utf8')});}}],publicDir:'../vendor/3d-director-desk/public',resolve:{alias:[{find:'@',replacement:here+'../vendor/3d-director-desk/src'},...['react-dom','react','three','@react-three/fiber','@react-three/drei','@emotion/react','@emotion/styled','@mui/material','@mui/icons-material','mobx-react-lite','mobx','mediabunny','tailwindcss'].map(name=>({find:name,replacement:here+'node_modules/'+name}))],dedupe:['react','react-dom','three','mobx']},build:{outDir:'../dist/director',emptyOutDir:true,chunkSizeWarningLimit:4000}});
