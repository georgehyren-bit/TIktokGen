import { NextResponse } from 'next/server';
import { spawn } from 'child_process';
import path from 'path';
import fs from 'fs/promises';

export const runtime = 'nodejs';

type Body = {
  category: string;
  musicId: string | null;
  introId: string | null;
  hookText?: string | null;
  editionText?: string | null;
  introFontFile?: string | null;
  hookFontSize?: number | null;
  editionFontSize?: number | null;
  introFontColor?: string | null;
  introStrokeColor?: string | null;
  introStrokeWidth?: number | null;
};

function nonEmptyLines(s: string) {
  return s
    .split(/\r?\n/g)
    .map((l) => l.trim())
    .filter(Boolean);
}

async function fileExists(p: string) {
  try {
    await fs.stat(p);
    return true;
  } catch {
    return false;
  }
}

export async function POST(req: Request) {
  try {
    console.log('POST /api/generate called');
    
    const body = (await req.json()) as Body;
    console.log('Request body:', body);

    if (!body.category) {
      return NextResponse.json({ ok: false, error: 'Missing category' }, { status: 400 });
    }

    const pythonBin = process.env.PYTHON_BIN || 'py'; // Use 'py' launcher on Windows
    const projectRoot = process.cwd();
    const scriptPath = path.join(projectRoot, 'generate.py');
    
    console.log('Python binary:', pythonBin);
    console.log('Project root:', projectRoot);
    console.log('Script path:', scriptPath);
    console.log('Script exists:', await fileExists(scriptPath));

    const args = [
      scriptPath,
      '--category',
      body.category,
      '--music-id',
      body.musicId ?? 'random',
      '--intro-id',
      body.introId ?? 'random'
    ];

    if (typeof body.hookText === 'string' && body.hookText.trim()) {
      args.push('--hook-text', body.hookText);
    }
    if (typeof body.editionText === 'string' && body.editionText.trim()) {
      args.push('--edition-text', body.editionText);
    }
    if (typeof body.introFontFile === 'string' && body.introFontFile.trim()) {
      args.push('--intro-font-file', body.introFontFile);
    }
    if (typeof body.hookFontSize === 'number' && Number.isFinite(body.hookFontSize)) {
      args.push('--hook-font-size', String(body.hookFontSize));
    }
    if (typeof body.editionFontSize === 'number' && Number.isFinite(body.editionFontSize)) {
      args.push('--edition-font-size', String(body.editionFontSize));
    }
    if (typeof body.introFontColor === 'string' && body.introFontColor.trim()) {
      args.push('--intro-font-color', body.introFontColor);
    }
    if (typeof body.introStrokeColor === 'string' && body.introStrokeColor.trim()) {
      args.push('--intro-stroke-color', body.introStrokeColor);
    }
    if (typeof body.introStrokeWidth === 'number' && Number.isFinite(body.introStrokeWidth)) {
      args.push('--intro-stroke-width', String(body.introStrokeWidth));
    }

    console.log('Python args:', args);

    const child = spawn(pythonBin, args, {
      cwd: projectRoot,
      env: process.env
    });

    let stdout = '';
    let stderr = '';

    child.stdout.on('data', (d: Buffer) => {
      stdout += d.toString();
    });

    child.stderr.on('data', (d: Buffer) => {
      stderr += d.toString();
    });

    const exitCode: number = await new Promise((resolve) => {
      child.on('close', resolve);
    });

    console.log('Python exit code:', exitCode);
    console.log('Python stdout:', stdout);
    console.log('Python stderr:', stderr);

    if (exitCode !== 0) {
      return NextResponse.json(
        { ok: false, error: `generate.py failed (exit ${exitCode})`, stdout, stderr },
        { status: 500 }
      );
    }

    const lines = nonEmptyLines(stdout);
    const last = lines[lines.length - 1] ?? '';

    let outputPath: string | null = null;

    try {
      const maybeJson = JSON.parse(last);
      if (maybeJson && typeof maybeJson.output_path === 'string') {
        outputPath = maybeJson.output_path;
      }
    } catch {
      outputPath = last || null;
    }

    if (!outputPath) {
      return NextResponse.json(
        { ok: false, error: 'generate.py did not report an output path', stdout, stderr },
        { status: 500 }
      );
    }

    const resolved = path.isAbsolute(outputPath)
      ? outputPath
      : path.join(projectRoot, outputPath);

    console.log('Resolved output path:', resolved);
    console.log('File exists at resolved path:', await fileExists(resolved));

    if (!(await fileExists(resolved))) {
      return NextResponse.json(
        {
          ok: false,
          error: `Output file not found: ${resolved}`,
          stdout,
          stderr
        },
        { status: 500 }
      );
    }

    const outDir = process.env.GENERATED_VIDEOS_DIR || 'public/generated';
    const outDirAbs = path.join(projectRoot, outDir);
    await fs.mkdir(outDirAbs, { recursive: true });

    const destName = `${Date.now()}.mp4`;
    const destPath = path.join(outDirAbs, destName);
    await fs.copyFile(resolved, destPath);

    const urlDir = outDir
      .replace(/\\/g, '/')
      .replace(/^public\//, '')
      .replace(/^public$/, '');
    const videoUrl = `/${urlDir}/${destName}`.replace(/\/+/g, '/');
    return NextResponse.json({
      ok: true,
      videoUrl,
      stdout,
      stderr
    });
  } catch (error: any) {
    console.error('Error in /api/generate:', error);
    return NextResponse.json(
      { ok: false, error: error?.message || 'Unknown error', stdout: '', stderr: '' },
      { status: 500 }
    );
  }
}
