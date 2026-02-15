'use client';

import { useEffect, useMemo, useState } from 'react';
import { supabase } from '@/lib/supabase';
import type { ImageAsset } from '@/lib/db';
import { Button, Input, Label } from '@/components/Form';
import { Card } from '@/components/Card';
import { PageHeader } from '@/components/PageHeader';

export default function ImageAssetsPage() {
  const [assets, setAssets] = useState<ImageAsset[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [uploadedPath, setUploadedPath] = useState<string | null>(null);
  const [tags, setTags] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const publicUrl = useMemo(() => {
    if (!uploadedPath) return null;
    return supabase.storage.from('images').getPublicUrl(uploadedPath).data.publicUrl;
  }, [uploadedPath]);

  async function refresh() {
    const res = await supabase
      .from('image_assets')
      .select('id,file_path,tags,bucket')
      .order('id', { ascending: false });

    if (res.error) throw res.error;
    setAssets(res.data ?? []);
  }

  useEffect(() => {
    refresh().catch((e) => setError(e?.message ?? String(e)));
  }, []);

  async function upload() {
    setError(null);
    if (!file) return;

    setBusy(true);
    try {
      const ext = (file.name.split('.').pop() ?? 'jpg').toLowerCase();
      const path = `${crypto.randomUUID()}.${ext}`;

      const up = await supabase.storage.from('images').upload(path, file, {
        contentType: file.type
      });
      if (up.error) throw up.error;

      setUploadedPath(path);
      setTags('');
      await refresh();
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveMetadata() {
    setError(null);
    if (!uploadedPath) return;

    setBusy(true);
    try {
      const ins = await supabase.from('image_assets').insert({
        file_path: uploadedPath,
        tags,
        bucket: 'images'
      });
      if (ins.error) throw ins.error;

      setUploadedPath(null);
      setFile(null);
      setTags('');
      await refresh();
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Images"
        subtitle="Upload JPGs to the images bucket, then save Tags into image_assets."
      />

      <div className="grid gap-6">
        <Card>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <Label>JPG File</Label>
              <Input
                type="file"
                accept="image/jpeg,image/jpg"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
              <div className="mt-3">
                <Button onClick={upload} disabled={!file || busy}>
                  {busy ? 'Uploading...' : 'Upload'}
                </Button>
              </div>
            </div>

            <div>
              <Label>After upload: Tags</Label>
              <Input
                placeholder="e.g. Cars, Luxury"
                value={tags}
                onChange={(e) => setTags(e.target.value)}
                disabled={!uploadedPath || busy}
              />
              <div className="mt-3 flex items-center gap-3">
                <Button onClick={saveMetadata} disabled={!uploadedPath || busy}>
                  Save Metadata
                </Button>
                {publicUrl ? (
                  <a
                    className="text-sm text-white/70 hover:text-white"
                    href={publicUrl}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Preview
                  </a>
                ) : null}
              </div>
            </div>
          </div>

          {error ? <div className="mt-4 text-sm text-red-300">{error}</div> : null}
        </Card>

        <Card>
          <div className="text-sm font-medium text-white/80">Existing image_assets</div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-white/60">
                <tr>
                  <th className="py-2 pr-4">ID</th>
                  <th className="py-2 pr-4">File</th>
                  <th className="py-2 pr-4">Tags</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id} className="border-t border-white/10">
                    <td className="py-2 pr-4 text-white/70">{a.id}</td>
                    <td className="py-2 pr-4 text-white/90">{a.file_path}</td>
                    <td className="py-2 pr-4 text-white/90">{a.tags}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}
