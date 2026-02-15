'use client';

import { useEffect, useMemo, useState } from 'react';
import { supabase } from '@/lib/supabase-client';
import type { ImageAsset, IntroAsset, MusicAsset } from '@/lib/db';
import { splitTags } from '@/lib/tags';
import { Card } from '@/components/Card';
import { Button, Input, Label, Select } from '@/components/Form';
import { PageHeader } from '@/components/PageHeader';

type GenerateRequest = {
  category: string;
  musicId: string | null;
  introId: string | null;
  hookText?: string | null;
  editionText?: string | null;
  hookFontSize?: number | null;
  editionFontSize?: number | null;
  introFontColor?: string | null;
  introStrokeColor?: string | null;
  introStrokeWidth?: number | null;
};

type GenerateResponse =
  | {
      ok: true;
      videoUrl: string;
      stdout: string;
      stderr: string;
    }
  | {
      ok: false;
      error: string;
      stdout?: string;
      stderr?: string;
    };

export default function CreateVideoPage() {
  const [images, setImages] = useState<ImageAsset[]>([]);
  const [music, setMusic] = useState<MusicAsset[]>([]);
  const [intros, setIntros] = useState<IntroAsset[]>([]);

  const [category, setCategory] = useState('');
  const [musicId, setMusicId] = useState<'random' | string>('random');
  const [introId, setIntroId] = useState<'random' | string>('random');

  const [hookText, setHookText] = useState('Wallpapers You Will\nDie For');
  const [editionText, setEditionText] = useState('Football edition');
  const [hookFontSize, setHookFontSize] = useState('84');
  const [editionFontSize, setEditionFontSize] = useState('72');
  const [introStrokeWidth, setIntroStrokeWidth] = useState('8');

  const [processing, setProcessing] = useState(false);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastStdout, setLastStdout] = useState<string | null>(null);
  const [lastStderr, setLastStderr] = useState<string | null>(null);

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const img of images) {
      for (const tag of splitTags(img.tags)) set.add(tag);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [images]);

  useEffect(() => {
    if (!category && categories.length > 0) setCategory(categories[0]);
  }, [categories, category]);

  useEffect(() => {
    console.log('useEffect in CreateVideoPage is running');
    
    // Simple test - just log something immediately
    console.log('About to call load()...');
    
    let cancelled = false;

    async function load() {
      console.log('load() function called');
      try {
        // Test just images first with timeout
        console.log('Starting image query...');
        
        // Add timeout to prevent hanging
        const timeoutPromise = new Promise((_, reject) => 
          setTimeout(() => reject(new Error('Query timeout after 10 seconds')), 10000)
        );
        
        const queryPromise = supabase.from('image_assets').select('id,file_path,tags,bucket').order('id', { ascending: false });
        
        const imgRes = await Promise.race([queryPromise, timeoutPromise]) as any;
        console.log('Image query completed:', imgRes);
        
        if (imgRes.error) {
          console.error('Image query error:', imgRes.error);
          throw imgRes.error;
        }

        console.log('Setting images...');
        setImages(imgRes.data ?? []);
        console.log('Images set:', imgRes.data);
        
        // Test tags extraction
        const tags = imgRes.data?.map((img: ImageAsset) => ({ id: img.id, tags: img.tags, type: typeof img.tags }));
        console.log('Raw tags from each image:', tags);
        
        const allRawTags = imgRes.data?.flatMap((img: ImageAsset) => img.tags) || [];
        console.log('All raw tags before splitting:', allRawTags);

        const categories = Array.from(new Set(imgRes.data?.flatMap((img: ImageAsset) => {
          const split = splitTags(img.tags);
          console.log(`Image ID: ${img.id}, Raw Tags: '${img.tags}', Split Tags:`, split);
          return split;
        }) || []));
        console.log('Categories extracted:', categories);
        
        console.log('Loading music and intros...');
        // Restore music and intros loading
        const musicRes = await supabase.from('music_assets').select('id,file_path,beat_drop_time,bucket').order('id', { ascending: false });
        const introRes = await supabase.from('intro_assets').select('id,file_path,bucket').order('id', { ascending: false });

        console.log('Music query result:', musicRes);
        console.log('Intro query result:', introRes);

        if (musicRes.error) throw musicRes.error;
        if (introRes.error) throw introRes.error;

        setMusic(musicRes.data ?? []);
        setIntros(introRes.data ?? []);
        console.log('All data loaded successfully!');
      } catch (error: any) {
        console.error('Error in load():', error);
        console.error('Error details:', JSON.stringify(error, null, 2));
        setError(`Database error: ${error?.message || JSON.stringify(error)}`);
      }
    }

    load().catch((e) => setError(e?.message ?? String(e)));

    return () => {
      cancelled = true;
    };
  }, []);

  async function onGenerate() {
    setProcessing(true);
    setError(null);
    setVideoUrl(null);
    setLastStdout(null);
    setLastStderr(null);

    try {
      const hookSize = Number(hookFontSize);
      const editionSize = Number(editionFontSize);
      const strokeW = Number(introStrokeWidth);

      const payload: GenerateRequest = {
        category: category || 'test',
        musicId: musicId || null,
        introId: introId || null,
        hookText: hookText || null,
        editionText: editionText || null,
        hookFontSize: Number.isFinite(hookSize) ? hookSize : null,
        editionFontSize: Number.isFinite(editionSize) ? editionSize : null,
        introFontColor: 'white',
        introStrokeColor: 'black',
        introStrokeWidth: Number.isFinite(strokeW) ? strokeW : null,
      };

      const res = await fetch('/api/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...payload,
        }),
      });

      const json: GenerateResponse | null = await res.json().catch(() => null);

      if (!res.ok || !json || !json.ok) {
        const errMsg = (json && !json.ok && typeof json.error === "string" && json.error) ? json.error : 'Failed to generate video';
        setLastStdout(json && 'stdout' in json && typeof json.stdout === 'string' ? json.stdout : null);
        setLastStderr(json && 'stderr' in json && typeof json.stderr === 'string' ? json.stderr : null);
        throw new Error(errMsg);
      }

      setVideoUrl(json.videoUrl);
      setLastStdout(typeof json.stdout === 'string' ? json.stdout : null);
      setLastStderr(typeof json.stderr === 'string' ? json.stderr : null);
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setProcessing(false);
    }
  }

  const canGenerate = !processing; // Remove category requirement

  return (
    <div>
      <PageHeader
        title="Create Video"
        subtitle="Choose a category (image tag), music, and intro. Then run generate.py via /api/generate."
      />

      <div className="grid gap-6">
        {/* Error Display */}
        {error ? (
          <div className="bg-red-500/20 border border-red-500 text-red-300 p-4 rounded-lg">
            <strong>Error:</strong> {error}
          </div>
        ) : null}

        {/* Debug Info */}
        <div className="text-xs text-white/50 bg-bg-800 p-2 rounded">
          Debug: Images loaded: {images.length} | Categories: {categories.join(', ')} | Current category: {category || 'none'}
        </div>

        <Card>
          <div className="grid gap-4 md:grid-cols-3">
            <div>
              <Label>Category</Label>
              <Select value={category} onChange={(e) => setCategory(e.target.value)}>
                {categories.length === 0 ? (
                  <option value="">No tags found</option>
                ) : (
                  categories.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))
                )}
              </Select>
            </div>

            <div>
              <Label>Music</Label>
              <Select value={musicId} onChange={(e) => setMusicId(e.target.value)}>
                <option value="random">Random</option>
                {music.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.file_path}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <Label>Intro</Label>
              <Select value={introId} onChange={(e) => setIntroId(e.target.value)}>
                <option value="random">Random</option>
                {intros.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.file_path}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <div className="mt-5 flex flex-col sm:flex-row sm:items-center gap-3">
            <Button onClick={onGenerate} disabled={!canGenerate} className="w-full sm:w-auto">
              {processing ? (
                <span className="flex items-center gap-2">
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></div>
                  Processing...
                </span>
              ) : (
                'Generate'
              )}
            </Button>
          </div>
        </Card>

        <Card>
          <div className="text-sm font-medium text-white/80">Intro Text</div>
          <div className="mt-3 grid gap-4 md:grid-cols-2">
            <div>
              <Label>Hook Text (use \\n for line breaks)</Label>
              <textarea
                aria-label="Hook Text"
                placeholder="Wallpapers You Will\nDie For"
                value={hookText}
                onChange={(e) => setHookText(e.target.value)}
                rows={3}
                className="w-full rounded-md bg-bg-900 border border-white/10 px-3 py-2 text-sm text-white outline-none focus:ring-2 focus:ring-white/20"
              />
            </div>
            <div>
              <Label>Edition Text</Label>
              <Input value={editionText} onChange={(e) => setEditionText(e.target.value)} />
              <div className="mt-3 grid grid-cols-3 gap-3">
                <div>
                  <Label>Hook Size</Label>
                  <Input value={hookFontSize} onChange={(e) => setHookFontSize(e.target.value)} />
                </div>
                <div>
                  <Label>Edition Size</Label>
                  <Input value={editionFontSize} onChange={(e) => setEditionFontSize(e.target.value)} />
                </div>
                <div>
                  <Label>Stroke Width</Label>
                  <Input value={introStrokeWidth} onChange={(e) => setIntroStrokeWidth(e.target.value)} />
                </div>
              </div>
            </div>
          </div>
        </Card>

        <Card>
          <div className="text-sm font-medium text-white/80">Output</div>
          <div className="mt-3">
            {videoUrl ? (
              <div className="space-y-4">
                <div className="bg-green-500/20 border border-green-500 text-green-300 p-4 rounded-lg">
                  <strong>Video Generated Successfully!</strong>
                  <div className="mt-2 text-sm">Your video has been created and is ready to play.</div>
                  <div className="mt-2 text-xs text-green-400">File: {videoUrl}</div>
                </div>

                {/* Video Player */}
                <div className="aspect-[9/16] bg-black rounded-lg overflow-hidden">
                  <video
                    src={videoUrl}
                    controls
                    autoPlay
                    playsInline
                    preload="metadata"
                    className="w-full h-full object-contain"
                  />
                </div>
              </div>
            ) : (
              <div className="text-sm text-white/60">Generated video will appear here.</div>
            )}

            {lastStdout || lastStderr ? (
              <div className="mt-4 text-xs text-white/70 bg-bg-800 p-3 rounded overflow-x-auto">
                {lastStdout ? <pre className="whitespace-pre-wrap">{lastStdout}</pre> : null}
                {lastStderr ? <pre className="mt-2 whitespace-pre-wrap text-red-200">{lastStderr}</pre> : null}
              </div>
            ) : null}
          </div>
        </Card>
      </div>
    </div>
  );
}
