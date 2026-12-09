"use client";

import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  type ScannerCategory,
  type ScanningUpdate,
  type SettingsOverview,
  type SeverityName,
  fieldOnlyErrors,
  saveErrorMessage,
  useUpdateScanning,
} from "@/lib/api/settings";
import { cn } from "@/lib/utils";

import { FieldHelp, FieldMessage, FormAlert, SettingsCard, SubmitButton, describedBy } from "./form-bits";
import { CATEGORIES, SEVERITIES } from "./options";
import {
  CATEGORIES_MESSAGE,
  MAX_FILE_SIZE_MESSAGE,
  parseGlobs,
  parseMaxFileSize,
  validateGlobs,
} from "./validation";

type Field = keyof ScanningUpdate;
type Errors = Partial<Record<Field, string>>;

function SeverityLabel({ value }: { value: SeverityName }) {
  const option = SEVERITIES.find((s) => s.value === value);
  return (
    <span className="flex items-center gap-2">
      <span aria-hidden="true" className={cn("size-2 rounded-full", option?.dot)} />
      {option?.label}
    </span>
  );
}

export function ScanningSection({ data }: { data: SettingsOverview["scanning"] }) {
  const update = useUpdateScanning();
  const [severity, setSeverity] = useState<SeverityName>(data.min_severity);
  const [categories, setCategories] = useState<ScannerCategory[]>(data.enabled_categories);
  const [globsText, setGlobsText] = useState(data.excluded_globs.join("\n"));
  const [maxSize, setMaxSize] = useState(String(data.max_file_size_kb));
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<unknown>(null);

  const toggle = (value: ScannerCategory, checked: boolean) =>
    setCategories((current) =>
      // Keep the canonical order regardless of click order.
      CATEGORIES.map((c) => c.value).filter((c) => (c === value ? checked : current.includes(c))),
    );

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const globs = parseGlobs(globsText);
    const size = parseMaxFileSize(maxSize);
    const found: Errors = {
      enabled_categories: categories.length === 0 ? CATEGORIES_MESSAGE : undefined,
      excluded_globs: validateGlobs(globs) ?? undefined,
      max_file_size_kb: size === null ? MAX_FILE_SIZE_MESSAGE : undefined,
    };
    setErrors(found);
    if (Object.values(found).some(Boolean) || size === null) return;

    update.mutate(
      { min_severity: severity, enabled_categories: categories, excluded_globs: globs, max_file_size_kb: size },
      {
        onSuccess: () => toast.success("Scanning preferences saved."),
        onError: (error) => {
          const fields = fieldOnlyErrors(error);
          if (Object.keys(fields).length > 0) setErrors(fields as Errors);
          else setFormError(error);
        },
      },
    );
  };

  return (
    <SettingsCard
      id="scanning"
      title="Scanning preferences"
      description="Defaults applied when scans run in Phase 3."
      onSubmit={onSubmit}
      footer={<SubmitButton pending={update.isPending}>Save scanning preferences</SubmitButton>}
    >
      <FormAlert message={formError ? saveErrorMessage(formError) : null} />
      <div className="flex flex-col gap-2">
        <Label id="scan-severity-label">Minimum severity</Label>
        <Select
          items={SEVERITIES.map(({ value, label }) => ({ value, label }))}
          value={severity}
          onValueChange={(value) => value && setSeverity(value as SeverityName)}
        >
          <SelectTrigger aria-labelledby="scan-severity-label" className="h-9 w-full">
            <SelectValue>{(value: SeverityName) => <SeverityLabel value={value} />}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            {SEVERITIES.map((s) => (
              <SelectItem key={s.value} value={s.value}>
                <SeverityLabel value={s.value} />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <FieldMessage id="scan-severity-error">{errors.min_severity}</FieldMessage>
      </div>
      <fieldset
        className="flex flex-col gap-2"
        aria-describedby={describedBy("scan-categories-help", errors.enabled_categories && "scan-categories-error")}
      >
        <legend className="mb-2 text-sm leading-5 font-semibold">Scanner categories</legend>
        <div className="flex flex-wrap gap-4">
          {CATEGORIES.map((c) => (
            <div key={c.value} className="flex items-center gap-2">
              <Checkbox
                aria-labelledby={`scan-cat-${c.value}`}
                checked={categories.includes(c.value)}
                onCheckedChange={(checked) => toggle(c.value, checked === true)}
              />
              <span id={`scan-cat-${c.value}`} className="text-sm leading-5">
                {c.label}
              </span>
              {c.helper ? (
                <span className="text-xs leading-4 text-muted-foreground">({c.helper})</span>
              ) : null}
            </div>
          ))}
        </div>
        <FieldHelp id="scan-categories-help">At least one category is required.</FieldHelp>
        <FieldMessage id="scan-categories-error">{errors.enabled_categories}</FieldMessage>
      </fieldset>
      <div className="flex flex-col gap-2">
        <Label htmlFor="scan-globs">Excluded paths</Label>
        <Textarea
          id="scan-globs"
          rows={4}
          className="font-mono"
          spellCheck={false}
          value={globsText}
          onChange={(e) => setGlobsText(e.target.value)}
          aria-invalid={errors.excluded_globs ? true : undefined}
          aria-describedby={describedBy("scan-globs-help", errors.excluded_globs && "scan-globs-error")}
        />
        <FieldHelp id="scan-globs-help">
          One glob per line, up to 50. Example: <code className="font-mono">vendor/**</code>
        </FieldHelp>
        <FieldMessage id="scan-globs-error">{errors.excluded_globs}</FieldMessage>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="scan-max-size">Max file size (KB)</Label>
        <Input
          id="scan-max-size"
          type="number"
          inputMode="numeric"
          min={1}
          max={10240}
          step={1}
          className="w-40 tabular-nums"
          value={maxSize}
          onChange={(e) => setMaxSize(e.target.value)}
          aria-invalid={errors.max_file_size_kb ? true : undefined}
          aria-describedby={describedBy("scan-max-size-help", errors.max_file_size_kb && "scan-max-size-error")}
        />
        <FieldHelp id="scan-max-size-help">Files larger than this are skipped. 1–10240 KB.</FieldHelp>
        <FieldMessage id="scan-max-size-error">{errors.max_file_size_kb}</FieldMessage>
      </div>
    </SettingsCard>
  );
}
