import sys
from pathlib import Path


# Keep direct script execution compatible without relying on the legacy
# machine-specific PackageImporter search paths.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

# This script is the PyTorch-only classifier entrypoint. Disable optional
# TensorFlow discovery before importing any ML runtime; otherwise an installed
# but incompatible Windows TensorFlow DLL can break "from transformers import BertModel".
import os
from BertScript.classifier_stage import configure_pytorch_transformers_backend
from BertScript.prediction_alignment import indexed_prediction_batch, restore_prediction_order
from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.prediction_source import load_prediction_source
from BertScript.prediction_model_identity import capture_model_manifest
from BertScript.training_input_observation import DEV_LIMIT, observe_training_split, stage1_match
from BertScript.training_receipt import build_training_receipt, run_training_with_receipt

configure_pytorch_transformers_backend()

import setproctitle
import torch
import math
import json
import platform

from time import sleep
from tqdm import tqdm, trange

from text_category_profiler.core.torch_compat import disable_unsupported_windows_compile

if disable_unsupported_windows_compile(torch):
    print("Windows detected: using eager PyTorch execution (torch.compile disabled).")

#import numpy as np
#from sklearn.metrics import mean_absolute_error

from sklearn.metrics import precision_recall_fscore_support
from sklearn.metrics import accuracy_score
from transformers import BertModel
from transformers import AutoTokenizer
from transformers import pipeline
from transformers import Trainer
from transformers import AutoModelForSequenceClassification
from transformers import TrainingArguments

from text_category_profiler.core.utilities import SplitList
from text_category_profiler.core.utilities import flattenList
from text_category_profiler.core.utilities import SortedDictWithValue
from text_category_profiler.concurrency.MP_utils import MPlogger
from text_category_profiler.concurrency.MP_utils import multicoreJob
from text_category_profiler.pipeline.TCF_utils import ClassfierOptionParser
from text_category_profiler.diagnostics.device import report_classifier_device
from text_category_profiler.pipeline.TCF_utils import datasetDirOutputDirPickers
from text_category_profiler.pipeline.TCF_utils import get_base_model_checkpoint
from text_category_profiler.pipeline.TCF_utils import inspect_pytorch_output_candidate
from text_category_profiler.data.DB_utils import sqlite3Query
from text_category_profiler.core.model_paths import resolve_local_model_directory
from text_category_profiler.pipeline.TextClassfier_utils import getTopicLabelList


class classifierJob:
    def __init__(self,testSet,finetuned_checkpoint,
                 device=0,batch_size=8,return_all_scores=False,
                 max_length=180, sample_start=None):
        self.testSet = testSet
        self.finetuned_checkpoint = finetuned_checkpoint
        self.device = device
        self.batch_size = batch_size
        self.return_all_scores = return_all_scores
        self.max_length = max_length
        self.sample_start = sample_start
    def show(self):
        print(f"The length of testSet is {len(self.testSet)}")
    def proc(self):
        classifier = pipeline("text-classification", 
                              model=self.finetuned_checkpoint,
                              tokenizer=self.finetuned_checkpoint, 
                              truncation=True,max_length=self.max_length,
                              device=self.device,
                              batch_size=self.batch_size,
                              return_all_scores=self.return_all_scores
                              )
        predictions = classifier(self.testSet)
        if self.sample_start is None:
            return predictions
        return indexed_prediction_batch(self.sample_start, len(self.testSet), predictions)
    
def LoadSamples(
        sql3File,label2id={},istest = False,nSampleUPD = math.inf,
        allow_empty=False):
    #sqlCols = ['OutLabel','text']
    print(f"Loading data from {sql3File}, istest = {istest}")
    query = 'SELECT Count(*) FROM sampleSrc;'
    count_result = sqlite3Query(sql3File,query = query, ListForm=True)
    if not count_result or count_result[0] == 0:
        if allow_empty:
            print(f"No samples found in optional dataset {sql3File}; skip loading it.")
            return []
        raise ValueError(f"Required dataset is missing or empty: {sql3File}")
    totalrow = count_result[0]
    if nSampleUPD < totalrow:
        print("="*50)
        print(f"nSampleUPD {nSampleUPD} < #input samples {totalrow}, LoadSamples will only load {nSampleUPD} samples")
        print("="*50)
        totalrow = min(totalrow,nSampleUPD)
    samples = []
    progress = tqdm(total=totalrow)
    MES = f"Loading samples from {sql3File}"
    print(MES)
    cnt = 0
    if istest:
        sqlCols = ['text']
        colList=','.join(sqlCols)
        query = f'SELECT {colList} FROM sampleSrc;'           
        cur = sqlite3Query(sql3File,query = query, ListForm=False)
        for qures in cur.fetchall():
        #cur = sqlite3Query(sql3File,query = query, ListForm=True)
        #for qures in cur:
            progress.update(1)
            samples.append(qures[0])
            cnt += 1
            if cnt >= nSampleUPD:
                break
            
    elif not istest:
        if label2id == {}:
            print("Input label2id is {}. But for loading training \
                  or validation dataset, the label2id dict is NEEDED. Abort.")
            raise Exception
        sqlCols = ['OutLabel','text']
        colList=','.join(sqlCols)
        query = f'SELECT {colList} FROM sampleSrc;'           
        cur = sqlite3Query(sql3File,query = query, ListForm=False)
        for qures in cur.fetchall():
        #cur = sqlite3Query(sql3File,query = query, ListForm=True)
        #for qures in cur:
            progress.update(1)
            #samp:樣本字典
            samp = {"labels":label2id[qures[0]],"text":qures[1]}
            samp.update(tokenize_text(samp['text']))
            del(samp['text'])
            samples.append(samp)
            cnt += 1
            if cnt >= nSampleUPD:
                break
    return samples

def tokenize_text(text):
    return tokenizer(text, truncation=True, max_length=args.MaxSeqLength)

def compute_metrics(pred):
    labels = pred.label_ids
    preds = pred.predictions.argmax(-1)
    precision, recall, f1, _ = precision_recall_fscore_support(
        labels, preds, average='micro')
    acc = accuracy_score(labels, preds)
    return {
        'accuracy': acc,
        'f1': f1,
        'precision': precision,
        'recall': recall
    }


def validation_runtime_config(validation_samples):
    """Return whether evaluation can run and its Trainer strategy value."""

    has_validation = len(validation_samples) > 0
    return has_validation, ("steps" if has_validation else "no")


def optimizer_checkpoint_config(save_optimizer):
    """Return Trainer setting and a user-facing optimizer checkpoint notice."""

    if save_optimizer:
        return False, (
            "Optimizer checkpoint: optimizer.pt WILL be kept. "
            "To disable it, use --SaveOptimizer false (the default)."
        )
    return True, (
        "Optimizer checkpoint: optimizer.pt will NOT be kept. "
        "To keep it, use --SaveOptimizer true."
    )

def trainModel():
    label_names = getTopicLabelList(outputDir)
    id2label = {idx:label for idx, label in enumerate(label_names)}
    
    label2id = {v:k for k,v in id2label.items()}
    
    tokenized_dataset = {}
    tokenized_dataset['train']=[]
    tokenized_dataset['validation']=[]
    
    capture = getattr(args, "CaptureTrainingEvidence", False)
    loaded_data = None
    if capture:
        observed = {}
        for split, field in (("train", "train"), ("dev", "validation")):
            optional = split == "dev"
            tokenized_dataset[field], observed[split] = observe_training_split(
                Path(datasetDir) / f"{split}.sql3", label2id, tokenize_text,
                lambda text: len(tokenizer(text, truncation=False, verbose=False)["input_ids"]),
                limit=DEV_LIMIT if optional else None, optional=optional)
        loaded_data = {"splits": observed, "stage1": stage1_match(datasetDir, observed)}
    else:
        tokenized_dataset["train"] = LoadSamples(os.path.join(datasetDir, "train.sql3"), label2id)
        tokenized_dataset["validation"] = LoadSamples(
            os.path.join(datasetDir, "dev.sql3"), label2id, nSampleUPD=DEV_LIMIT, allow_empty=True)
    has_validation, evaluation_strategy = validation_runtime_config(
        tokenized_dataset['validation']
    )
    
    if torch.cuda.is_available():
        total = torch.cuda.get_device_properties(0).total_memory
        reserved = torch.cuda.memory_reserved(0)
        alloc = torch.cuda.memory_allocated(0)
        free = total-alloc
        print("free gpu memory",free)
        batch_size = max(1, int(free/1100000000))
    else:
        batch_size = 12
    print(
        "Finished loading/tokenizing datasets. "
        f"train samples={len(tokenized_dataset['train'])}, "
        f"validation samples={len(tokenized_dataset['validation'])}. "
        "The next tqdm progress bar is Hugging Face Trainer training/evaluation, "
        "not SQLite dataset loading."
    )
        
    #batch_size = 6
    #print("batch_size",batch_size)
    num_labels = len(label_names)
    model = AutoModelForSequenceClassification.from_pretrained(model_checkpoint, num_labels=num_labels, label2id=label2id, id2label=id2label, trust_remote_code=True)
    model_name = model_checkpoint.split("/")[-1]
        
    num_train_epochs = 3
    logging_steps = max(1, len(tokenized_dataset["train"]) // (batch_size * num_train_epochs))
    train_steps_per_epoch = math.ceil(len(tokenized_dataset["train"]) / batch_size)
    expected_train_steps = train_steps_per_epoch * num_train_epochs
    save_only_model, optimizer_notice = optimizer_checkpoint_config(
        args.SaveOptimizer
    )
    print(
        f"Training configuration: batch_size={batch_size}, "
        f"num_train_epochs={num_train_epochs}, "
        f"expected training steps={expected_train_steps}."
    )
    print(optimizer_notice)
    
    # 共用參數
    common_args = dict(
        output_dir=outputDir,
        eval_steps=50,
        save_strategy="epoch",
        save_total_limit=1,
        save_only_model=save_only_model,
        learning_rate=2e-5,
        num_train_epochs=num_train_epochs,
        weight_decay=0.01,
        logging_steps=logging_steps,
        per_device_train_batch_size=batch_size,
        per_device_eval_batch_size=batch_size,
    )

    if not has_validation:
        print(
            "Validation dataset is empty; Hugging Face Trainer evaluation is "
            "disabled for this training run."
        )
    
    # 嘗試使用 evaluation_strategy，若失敗則 fallback 到 eval_strategy（新版 dev）
    try:
        training_args = TrainingArguments(
            evaluation_strategy=evaluation_strategy,
            **common_args
        )
    except TypeError as e:
        print(f"⚠️發生TypeError:{e} 使用 eval_strategy（開發版 API）")
        training_args = TrainingArguments(
            eval_strategy=evaluation_strategy,
            **common_args
        )
    
    prepared = None
    if capture:
        prepared = build_training_receipt(
            labels=label_names, train_rows=tokenized_dataset["train"],
            dev_rows=tokenized_dataset["validation"], model_type=args.ModelType,
            max_length=args.MaxSeqLength, batch_size=batch_size, epochs=num_train_epochs,
            evaluation_strategy=evaluation_strategy, save_only_model=save_only_model, loaded_data=loaded_data)

    trainer = Trainer(
        model,
        training_args,
        train_dataset=tokenized_dataset["train"],
        eval_dataset=(tokenized_dataset["validation"] if has_validation else None),
        tokenizer=tokenizer,
        compute_metrics=(compute_metrics if has_validation else None)
    )
    
    if prepared is None:
        trainer.train()
    else:
        receipt_path = run_training_with_receipt(
            trainer, os.path.join(datasetDir, "logs"), prepared, output_dir=outputDir)
        print(f"Training evidence: {receipt_path.name}")
    
    print("Finished Training Model.")
    print("="*50)

def PredictSamples(ActiveHTCZeroshot=False, capture_prediction_evidence=False):
    print(f"Start to predicting samples, the outputDir is {outputDir}")
    inspection = inspect_pytorch_output_candidate(outputDir)
    if not inspection.usable:
        raise ValueError(f"No usable PyTorch checkpoint in {outputDir}: "
                         f"{inspection.rejection_reason}")
    finetuned_checkpoint = os.path.join(outputDir, inspection.checkpoint)
    print(f"Selected fine-tuned checkpoint: {finetuned_checkpoint} ({inspection.model_file})")
    
    device = 0 if torch.cuda.is_available() else -1
    report_classifier_device(torch)
    
    batch_size = 8
    if device >= 0:
        nProcess = 1
        '''
        total = torch.cuda.get_device_properties(0).total_memory
        reserved = torch.cuda.memory_reserved(0)
        alloc = torch.cuda.memory_allocated(0)
        free = total-alloc
        singleThreadMemReq = 3*1000*1000*1000
        nProcess = int(free/singleThreadMemReq)
        '''
    elif device == -1:
        #nProcess = multicoreJob().ComputeNProcess()
        nProcessSPC = multicoreJob().ComputeSPCNProcess()
        nProcess = nProcessSPC
        #nProcess = 1
    '''
    if torch.cuda.is_available():
        total = torch.cuda.get_device_properties(0).total_memory
        reserved = torch.cuda.memory_reserved(0)
        alloc = torch.cuda.memory_allocated(0)
        free = total-alloc  # free inside reserved
        print("free gpu memory",free)
        batch_size = int(free/500000000)
    else:
        batch_size = 12
    '''
    
    testSet = []
    sql3File = os.path.join(datasetDir,"test.sql3")
    source_rows = source_dataset_sha256 = model_manifest = None
    if capture_prediction_evidence:
        testSet, source_rows, source_dataset_sha256 = load_prediction_source(sql3File)
        model_manifest = capture_model_manifest(
            finetuned_checkpoint, model_type=args.ModelType,
            label_path=os.path.join(outputDir, "TopicAnalysis_LabelList.txt"))
    else:
        testSet = LoadSamples(sql3File,istest=True)
    print(f"Use {nProcess} threads to predict.")
    return_all_scores = ActiveHTCZeroshot
    DTBJobs = []
    expected_spans = []
    sample_start = 0
    for testSetCK in SplitList(testSet, nChunks=nProcess):
        if not testSetCK:
            continue
        expected_spans.append((sample_start, len(testSetCK)))
        DTBJobs.append(classifierJob(
            testSet=testSetCK,
            finetuned_checkpoint=finetuned_checkpoint,
            device=device,
            batch_size=batch_size,
            return_all_scores=return_all_scores,
            max_length=args.MaxSeqLength,
            sample_start=sample_start,
        ))
        sample_start += len(testSetCK)
    if sample_start != len(testSet):
        raise ValueError("PREDICTION_INPUT_SPAN_MISMATCH")
    # Keep legacy output order, but do not rely on scheduler return order.
    MPresult = multicoreJob(
        DTBJobs, nProcess=nProcess,
        ShuffleJobs=False).run()
    test_result = restore_prediction_order(expected_spans, MPresult)
    if capture_prediction_evidence:
        after = capture_model_manifest(
            finetuned_checkpoint, model_type=args.ModelType,
            label_path=os.path.join(outputDir, "TopicAnalysis_LabelList.txt"))
        if after != model_manifest:
            raise ValueError("PREDICTION_MODEL_MANIFEST_CHANGED")
    
    '''
    for nProcess in range(1,6):
        DTBJobs = [classifierJob(
            testSet=testSetCK,
            finetuned_checkpoint=finetuned_checkpoint,
            device = device,
            batch_size = batch_size,
            ) for testSetCK in SplitList(testSet, nChunks=nProcess)]
        MPresult = multicoreJob(
            DTBJobs, nProcess=nProcess).run()
        test_result[nProcess] = flattenList(MPresult)
    for i in range(1,6):
        for j in range(i+1,6):
            print("="*50)
            print(i,j,test_result[i]==test_result[j])
            print(test_result[i][:10])
            print(test_result[j][:10])
    raise Exception
    '''
    testResultFN = f'test_results.tsv'
    #with open(os.path.join(outputDir, testResultFN),'wt',encoding='utf-8') as f_ts_result:
    if "windows" in platform.system().lower():
        os.system("chcp 65001")
    pred_output = open(os.path.join(datasetDir,"logs","pred_output.txt"),"wt",encoding="utf-8")
    HTCZeroShotProbUPD = 0.4
    nHTCZS = 0
    with open(os.path.join(datasetDir, testResultFN),'wt',encoding='utf-8') as f_ts_result:
        #print("testSet",testSet)
        for i,pred_Type in enumerate(test_result):
        #[{'label': '1992 Consensus', 'score': 8.835544917928928e-07}, {'label': '2016 Nice Truck Attack', 'score': 1.599908046046039e-07}]
            if ActiveHTCZeroshot == True:
                pred_Type = sorted(pred_Type,key=lambda x:x["score"],reverse=True)[:6]
                if pred_Type[0]['score'] < HTCZeroShotProbUPD:
                    nHTCZS += 1
                    try:
                        pred_output.write("="*50)
                        #pred_output.write(f"\npred_Type[:4]:{pred_Type[:4]}\n")
                        pred_output.write(json.dumps(pred_Type,sort_keys=True, indent=4))
                        pred_output.write(f"text:\n{testSet[i]}\n")
                        #print(f"text:\n{testSet[i].decode('utf-8')}")
                        #print("pred_Type[:4]",pred_Type[:4])
                    except Exception as e:
                        print(e)
                        pass
                f_ts_result.write(pred_Type[0]['label']+"\n")
            elif ActiveHTCZeroshot == False:
                f_ts_result.write(pred_Type['label']+"\n")
    if ActiveHTCZeroshot == True:
        pred_output.write(f"{len(test_result)}片測試集中，共有{nHTCZS}片推論結果之類別最高機率小於{HTCZeroShotProbUPD}")
    pred_output.close()
    if capture_prediction_evidence:
        evidence_path = publish_prediction_evidence(
            os.path.join(datasetDir, "logs"), inputs=testSet, predictions=test_result,
            ranked=ActiveHTCZeroshot, result_path=os.path.join(datasetDir, testResultFN),
            max_length=args.MaxSeqLength, source_rows=source_rows,
            source_dataset_sha256=source_dataset_sha256, model_manifest=model_manifest,
        )
        print(f"Prediction evidence: {evidence_path.name}")
            
if __name__=='__main__':
    setproctitle.setproctitle(f'TxCL_Transformer')
    
    args = ClassfierOptionParser()
    
    #model_checkpoint = "./xlm-roberta-base"
    configured_checkpoint = get_base_model_checkpoint(args.ModelType)
    model_checkpoint = (
        resolve_local_model_directory(configured_checkpoint)
        or configured_checkpoint
    )
    print(f"Model checkpoint: {model_checkpoint}")
    tokenizer = AutoTokenizer.from_pretrained(
        model_checkpoint,
        trust_remote_code=True,
    )
    
    #raise Exception
    
    os.environ["WANDB_DISABLED"] = "true"
    datasetDir, outputDir = datasetDirOutputDirPickers(args = args).proc()
    if args.BertDatasetSubDir != "":
        datasetDir = args.BertDatasetSubDir
    if args.modelDir != "":
        outputDir = args.modelDir
    
    if outputDir == "":
        outputDir = "dataset"
    # ClassfierOptionParser() already turns test on when neither train nor test
    # is requested. Do not force prediction after a train-only RunClassfier call.
    if args.train == True:
        trainModel()
    if args.test == True:
        PredictSamples(ActiveHTCZeroshot=args.ActiveHTCZeroshot,
                       capture_prediction_evidence=args.CapturePredictionEvidence)
