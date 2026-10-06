import { useEffect, useState } from 'react'
import type { ApiClient } from './api'
type Config={provider_id:string;label?:string;default_model?:string;model_catalog?:string[];base_url?:string;api_key_env?:string;api_key_secret_ref?:string}
export function ProviderConfigCards({api,profileId}:{api:ApiClient;profileId:string}){
 const [items,setItems]=useState<Config[]>([]);const [error,setError]=useState('')
 useEffect(()=>{void api.listProviderConfigs(profileId).then(value=>setItems(value as Config[])).catch(e=>setError(e instanceof Error?e.message:'Provider configs unavailable'))},[api,profileId])
 const save=async(item:Config)=>{try{await api.updateProviderConfig(profileId,item.provider_id,item);setError('Saved')}catch(e){setError(e instanceof Error?e.message:'Save failed')}}
 return <section><h4>Provider Config Cards</h4><p>Secret value editing is disabled until Secret Manager is available.</p>{error&&<p role="alert">{error}</p>}{items.map(item=><article key={item.provider_id}><strong>{item.provider_id}</strong><label>Default model<input value={item.default_model??''} onChange={e=>setItems(all=>all.map(x=>x===item?{...x,default_model:e.target.value}:x))}/></label><label>API key environment<input aria-label="api_key_env" value={item.api_key_env??''} onChange={e=>setItems(all=>all.map(x=>x===item?{...x,api_key_env:e.target.value}:x))}/></label><label>API key secret reference<input aria-label="api_key_secret_ref" value={item.api_key_secret_ref??''} onChange={e=>setItems(all=>all.map(x=>x===item?{...x,api_key_secret_ref:e.target.value}:x))}/></label><button onClick={()=>void save(item)}>Save provider config</button></article>)}</section>
}
