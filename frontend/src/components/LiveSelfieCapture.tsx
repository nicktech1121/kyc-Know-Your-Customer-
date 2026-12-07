"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";

export type ChallengeAction = "turn_left" | "turn_right";

interface LiveSelfieCaptureProps {
  onCaptureFrames: (files: File[], challenge: ChallengeAction) => void;
  onReset?: () => void;
  disabled?: boolean;
}

const CHALLENGES: { action: ChallengeAction; instruction: string }[] = [
  {
    action: "turn_right",
    instruction: "Tournez légèrement la tête vers la DROITE (capture auto)",
  },
  {
    action: "turn_left",
    instruction: "Tournez légèrement la tête vers la GAUCHE (capture auto)",
  },
];

function pickRandomChallenge(): { action: ChallengeAction; instruction: string } {
  const index = Math.floor(Math.random() * CHALLENGES.length);
  return CHALLENGES[index];
}

export function LiveSelfieCapture({
  onCaptureFrames,
  onReset,
  disabled = false,
}: LiveSelfieCaptureProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const motionCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const isRecordingRef = useRef<boolean>(false);
  const hasCapturedRef = useRef<boolean>(false);

  const [challenge, setChallenge] = useState<{ action: ChallengeAction; instruction: string }>(
    () => pickRandomChallenge()
  );
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [previewUrls, setPreviewUrls] = useState<string[]>([]);
  const [capturedFiles, setCapturedFiles] = useState<File[]>([]);
  const [isRecordingSequence, setIsRecordingSequence] = useState<boolean>(false);
  const [stepLabel, setStepLabel] = useState<string | null>(null);
  const [isConfirmed, setIsConfirmed] = useState<boolean>(false);
  const [isStarting, setIsStarting] = useState<boolean>(true);
  const [motionDetected, setMotionDetected] = useState<boolean>(false);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  }, []);

  const startCamera = useCallback(async () => {
    setCameraError(null);
    setIsStarting(true);
    setMotionDetected(false);
    hasCapturedRef.current = false;
    isRecordingRef.current = false;
    stopCamera();

    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error(
          "La caméra n'est pas accessible dans ce contexte (HTTPS ou localhost requis)."
        );
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
    } catch (err: unknown) {
      let message =
        "Impossible d'accéder à la caméra. Vérifiez les permissions du navigateur.";

      if (err instanceof DOMException) {
        if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
          message =
            "Aucune caméra détectée sur cet appareil. Connectez une webcam ou ouvrez l'application sur l'hôte.";
        } else if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
          message =
            "L'accès à la caméra a été refusé. Autorisez la caméra puis réessayez.";
        } else if (err.name === "NotReadableError") {
          message =
            "La caméra est déjà utilisée par une autre application ou un autre onglet.";
        }
      } else if (err instanceof Error) {
        message = err.message;
      }

      setCameraError(message);
    } finally {
      setIsStarting(false);
    }
  }, [stopCamera]);

  const snapSingleFrame = useCallback((frameIndex: number): Promise<File | null> => {
    return new Promise((resolve) => {
      const video = videoRef.current;
      const canvas = canvasRef.current;
      if (!video || !canvas) {
        resolve(null);
        return;
      }

      const width = video.videoWidth || 640;
      const height = video.videoHeight || 480;
      canvas.width = width;
      canvas.height = height;

      const ctx = canvas.getContext("2d");
      if (!ctx) {
        resolve(null);
        return;
      }

      ctx.save();
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
      ctx.drawImage(video, 0, 0, width, height);
      ctx.restore();

      canvas.toBlob(
        (blob) => {
          if (!blob) {
            resolve(null);
            return;
          }
          const file = new File(
            [blob],
            `selfie_frame_${frameIndex}_${Date.now()}.jpg`,
            { type: "image/jpeg" }
          );
          resolve(file);
        },
        "image/jpeg",
        0.92
      );
    });
  }, []);

  const triggerSequenceCapture = useCallback(async () => {
    if (isRecordingRef.current || hasCapturedRef.current || disabled) return;
    isRecordingRef.current = true;
    hasCapturedRef.current = true;
    setIsRecordingSequence(true);
    setMotionDetected(true);
    setStepLabel("Mouvement détecté — capture en cours...");

    // Capture silencieuse de 3 frames en arrière-plan pour la vivacité active
    const frames: File[] = [];
    const totalFrames = 3;
    const intervalMs = 450;

    for (let i = 0; i < totalFrames; i++) {
      setStepLabel(challenge.instruction);
      const file = await snapSingleFrame(i);
      if (file) {
        frames.push(file);
      }
      if (i < totalFrames - 1) {
        await new Promise((r) => setTimeout(r, intervalMs));
      }
    }

    setPreviewUrls((prev) => {
      prev.forEach((url) => URL.revokeObjectURL(url));
      return frames.map((f) => URL.createObjectURL(f));
    });

    setCapturedFiles(frames);
    setIsRecordingSequence(false);
    setStepLabel(null);
    setIsConfirmed(false);
    isRecordingRef.current = false;
    stopCamera();
  }, [challenge.instruction, disabled, snapSingleFrame, stopCamera]);

  // Détection légère du mouvement dans la zone du cercle bleu pour déclencher la capture auto
  useEffect(() => {
    if (isStarting || cameraError || previewUrls.length > 0 || disabled) return;

    if (!motionCanvasRef.current) {
      motionCanvasRef.current = document.createElement("canvas");
      motionCanvasRef.current.width = 96;
      motionCanvasRef.current.height = 72;
    }

    const mCanvas = motionCanvasRef.current;
    const mCtx = mCanvas.getContext("2d", { willReadFrequently: true });
    if (!mCtx) return;

    let prevGray: Float32Array | null = null;
    let streak = 0;
    const startedAt = Date.now();

    const interval = setInterval(() => {
      if (isRecordingRef.current || hasCapturedRef.current) return;
      // Laisse 1,2 s au démarrage pour stabiliser l'exposition et le cadrage
      if (Date.now() - startedAt < 1200) return;

      const video = videoRef.current;
      if (!video || video.readyState < 2) return;

      const w = mCanvas.width;
      const h = mCanvas.height;

      mCtx.save();
      mCtx.translate(w, 0);
      mCtx.scale(-1, 1);
      mCtx.drawImage(video, 0, 0, w, h);
      mCtx.restore();

      const data = mCtx.getImageData(0, 0, w, h).data;
      const gray = new Float32Array(w * h);
      for (let i = 0; i < w * h; i++) {
        const idx = i * 4;
        gray[i] = 0.299 * data[idx] + 0.587 * data[idx + 1] + 0.114 * data[idx + 2];
      }

      if (prevGray) {
        let leftEnergy = 0;
        let rightEnergy = 0;
        let count = 0;

        // Fenêtre centrale correspondant approximativement à la zone du cercle bleu
        const xStart = Math.floor(w * 0.28);
        const xEnd = Math.floor(w * 0.72);
        const xMid = Math.floor((xStart + xEnd) / 2);
        const yStart = Math.floor(h * 0.18);
        const yEnd = Math.floor(h * 0.82);

        for (let y = yStart; y < yEnd; y++) {
          for (let x = xStart; x < xEnd; x++) {
            const p = y * w + x;
            const diff = Math.abs(gray[p] - prevGray[p]);
            if (diff > 10) {
              if (x < xMid) {
                leftEnergy += diff;
              } else {
                rightEnergy += diff;
              }
              count++;
            }
          }
        }

        const totalDiff = leftEnergy + rightEnergy;
        const directionalBalance =
          challenge.action === "turn_right"
            ? rightEnergy - leftEnergy
            : leftEnergy - rightEnergy;

        if (count > 22 && totalDiff > 3000 && directionalBalance > 220) {
          streak += 1;
          setMotionDetected(true);
        } else {
          streak = Math.max(0, streak - 1);
          if (streak === 0) setMotionDetected(false);
        }

        if (streak >= 3) {
          clearInterval(interval);
          triggerSequenceCapture();
        }
      }

      prevGray = gray;
    }, 160);

    return () => clearInterval(interval);
  }, [cameraError, disabled, isStarting, previewUrls.length, challenge.action, triggerSequenceCapture]);

  useEffect(() => {
    startCamera();
    return () => {
      stopCamera();
      setPreviewUrls((prev) => {
        prev.forEach((url) => URL.revokeObjectURL(url));
        return [];
      });
    };
  }, [startCamera, stopCamera]);

  const handleRetake = () => {
    previewUrls.forEach((url) => URL.revokeObjectURL(url));
    setCapturedFiles([]);
    setPreviewUrls([]);
    setIsConfirmed(false);
    setChallenge(pickRandomChallenge());
    onReset?.();
    startCamera();
  };

  const handleConfirm = () => {
    if (capturedFiles.length < 3) return;
    setIsConfirmed(true);
    if (typeof onCaptureFrames === "function") {
      onCaptureFrames(capturedFiles, challenge.action);
    }
  };

  const mainPreviewUrl =
    previewUrls.length > 0 ? previewUrls[Math.floor(previewUrls.length / 2)] : null;

  return (
    <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">
            Selfie de vérification biométrique
          </h3>
          <p className="text-xs font-medium text-blue-600 mt-0.5">
            {challenge.instruction}
          </p>
        </div>
        <span className="rounded-full bg-blue-50 border border-blue-200 px-3 py-0.5 text-xs font-medium text-blue-700">
          Déclenchement auto
        </span>
      </div>

      {cameraError ? (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700 space-y-2">
          <p>{cameraError}</p>
          <button
            type="button"
            onClick={startCamera}
            className="rounded-md bg-red-600 px-3 py-1.5 font-medium text-white hover:bg-red-700"
          >
            Réessayer l&apos;accès caméra
          </button>
        </div>
      ) : (
        <div className="relative overflow-hidden rounded-xl bg-slate-950 aspect-video flex items-center justify-center">
          {!mainPreviewUrl ? (
            <>
              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                className="h-full w-full object-cover -scale-x-100"
              />
              {isStarting && (
                <div className="absolute inset-0 flex items-center justify-center bg-slate-900/70 text-xs text-white">
                  Démarrage de la caméra...
                </div>
              )}

              {/* Cercle de guidage bleu pendant la détection et la capture */}
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <div
                  className={`h-60 w-44 rounded-full border-[3px] transition-all duration-300 ${
                    isRecordingSequence || motionDetected
                      ? "border-blue-400 ring-8 ring-blue-500/35 shadow-[0_0_28px_rgba(59,130,246,0.7)] scale-[1.02]"
                      : "border-blue-500 ring-4 ring-blue-500/25 shadow-[0_0_20px_rgba(37,99,235,0.45)]"
                  }`}
                />
              </div>

              <div className="absolute bottom-3 inset-x-3 rounded-lg bg-blue-950/85 border border-blue-400/40 px-3 py-2 text-center text-xs font-semibold text-blue-100 backdrop-blur-xs">
                {stepLabel ||
                  "Placez votre visage dans le cercle bleu puis tournez légèrement la tête."}
              </div>
            </>
          ) : (
            <div className="relative w-full h-full flex items-center justify-center bg-slate-950">
              <img
                src={mainPreviewUrl}
                alt="Aperçu du selfie capturé"
                className="h-full w-full object-cover"
              />

              {/* Cercle bleu conservé après capture */}
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <div className="h-60 w-44 rounded-full border-[3px] border-blue-500 ring-4 ring-blue-500/30 shadow-[0_0_24px_rgba(37,99,235,0.55)]" />
              </div>

              <span className="absolute top-3 right-3 rounded-full bg-blue-600/90 px-3 py-1 text-[11px] font-medium text-white shadow-sm">
                Photo capturée
              </span>
            </div>
          )}
        </div>
      )}

      <canvas ref={canvasRef} className="hidden" />

      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-blue-600 font-medium">
          {isConfirmed ? "Selfie validé et prêt pour la vérification." : ""}
        </span>
        <div className="flex flex-wrap gap-2 justify-end">
          {!mainPreviewUrl ? (
            <button
              type="button"
              disabled={disabled || isStarting || isRecordingSequence || Boolean(cameraError)}
              onClick={triggerSequenceCapture}
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition"
            >
              {isRecordingSequence ? "Capture en cours..." : "Capturer maintenant"}
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={disabled}
                onClick={handleRetake}
                className="rounded-lg border border-blue-200 bg-blue-50/60 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-100/70 disabled:opacity-50 transition"
              >
                Reprendre
              </button>
              <button
                type="button"
                disabled={disabled || isConfirmed}
                onClick={handleConfirm}
                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition"
              >
                {isConfirmed ? "Selfie enregistré" : "Valider le selfie"}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
