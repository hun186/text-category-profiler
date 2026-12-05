import os
import sys
import io
import stat
from pathlib import Path

# Keep ``python BertScript/RunClassfier.py`` compatible without searching
# machine-specific legacy module directories.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

import time
import shutil
import platform
import setproctitle
from functools import partial

from TCF_Params.TCFParameters import BertClassfierPath
from text_category_profiler.core.utilities import getFNFromFullPath
from text_category_profiler.pipeline.TCF_utils import datasetDirOutputDirPickers
from text_category_profiler.pipeline.TCF_utils import get_testResFile_Name
from text_category_profiler.pipeline.TCF_utils import freeModelDirConformer
from text_category_profiler.pipeline.TCF_utils import ClearOldTestResFile
from text_category_profiler.pipeline.TCF_utils import ClassfierOptionParser
from text_category_profiler.pipeline.TCF_utils import PYTORCH_MODEL_TYPES
from text_category_profiler.pipeline.TCF_utils import _handoff_rename_noreplace
from text_category_profiler.pipeline.TCF_utils import _is_link_or_reparse
from text_category_profiler.core.utilities import MKDIR
from text_category_profiler.core.utilities import MKDIRandCopy
from text_category_profiler.core.utilities import getFNFromFullPath
from text_category_profiler.core.utilities import OSWALK
from text_category_profiler.core.conformer import freeGPUConformer
from text_category_profiler.core.conformer import HybridConformer
from text_category_profiler.core.utilities import WaitUntilFileIsStable
from text_category_profiler.concurrency.MP_utils import MPlogger
from text_category_profiler.data.DB_utils import sqlite3Query
from text_category_profiler.core.log_display import info
from text_category_profiler.core.log_display import key_values
from text_category_profiler.core.log_display import print_command
from text_category_profiler.core.log_display import section
from text_category_profiler.core.log_display import stage_banner
from text_category_profiler.core.log_display import stage_done
from text_category_profiler.core.log_display import summarize_sequence
from text_category_profiler.core.log_display import warning


def _display_model_command(command, log_path, background=False):
    section("RunClassfier model command", icon="🚀")
    key_values("Command output", [
        ("log file", log_path),
        ("stderr", "redirected to log"),
        ("background", background),
    ])
    print_command(command, label="Model command")


#def CopyModelRelatedFiles(BertDatasetSubDir, outputDir):
def WriteOccurringLabelList(BertDatasetSubDir):
    # 讀取有出現在 train.sql3 中的 Label，並寫到 Bert 參照的 LabelList File 內。
    # 訓練新模型時，label space 應以 train split 實際可學到的類別為準；
    # 否則完整 taxonomy 中沒有訓練樣本的 label 會進入 classifier head。
    sql3File = os.path.join(BertDatasetSubDir,"train.sql3")
    query = f'SELECT DISTINCT OutLabel FROM sampleSrc;'
    OccuringLabelList = sqlite3Query(
        sql3File, query = query,ListForm = True)
    labelListFile = os.path.join(BertDatasetSubDir,
            "TopicAnalysis_LabelList.txt")
    with open(labelListFile, 'wt',encoding='utf-8') as f:
        for y in sorted(set(OccuringLabelList)):
            f.write(y+"\n")
    return OccuringLabelList


_LABEL_LIST_NAME = "TopicAnalysis_LabelList.txt"
_LABEL_LIST_MAX_BYTES = 16_000_000


def _read_label_list_for_copy(path):
    """Read bounded regular-file bytes and the existing loader's ordered labels."""
    info = os.lstat(path)
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("CLASSIFIER_LABEL_LIST_NOT_REGULAR")
    with open(path, "rb") as handle:
        raw = handle.read(_LABEL_LIST_MAX_BYTES + 1)
    if not 1 <= len(raw) <= _LABEL_LIST_MAX_BYTES:
        raise ValueError("CLASSIFIER_LABEL_LIST_SIZE")
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ValueError("CLASSIFIER_LABEL_LIST_ENCODING") from exc
    labels = tuple(line.strip() for line in io.StringIO(text, newline=None))
    if (text.startswith("\ufeff") or not labels or len(set(labels)) != len(labels)
            or any(not label or "\x00" in label for label in labels)):
        raise ValueError("CLASSIFIER_LABEL_LIST_INVALID")
    return raw, labels


def _check_existing_label_list(src, des):
    """Read both lists; return source bytes/labels and whether destination exists.

    A missing destination is allowed; a missing source is not. This is an
    ordinary cooperative workspace check, not a hostile filesystem sandbox.
    """
    raw, labels = _read_label_list_for_copy(src)
    try:
        _, existing = _read_label_list_for_copy(des)
    except FileNotFoundError:
        return raw, labels, False
    if existing != labels:
        raise ValueError("CLASSIFIER_LABEL_LIST_INDEX_MISMATCH")
    return raw, labels, True


def _copy_or_verify_label_list(src, des):
    raw, labels, exists = _check_existing_label_list(src, des)
    if not exists:
        os.makedirs(os.path.dirname(des) or ".", exist_ok=True)
        try:
            # Exclusive creation: never overwrite a competing destination.
            # On write failure leave any partial file for operator inspection.
            with open(des, "xb") as handle:
                handle.write(raw)
        except FileExistsError:
            pass
    # Re-read both after the operation, including the competing-creator case.
    # Preserve newline/outer whitespace equivalence of the existing loader.
    if (_read_label_list_for_copy(src)[1] != labels
            or _read_label_list_for_copy(des)[1] != labels):
        raise ValueError("CLASSIFIER_LABEL_LIST_INDEX_MISMATCH")


def CopyModelRelatedFiles(
        srcDir, desDir,datasetDBDir="datasetDB",onlyLabelFile=False
        ):
        #可能會有training時WorkPool下的dataset目錄copy到BertScript下的output模型目錄
        #或test時，反向copy等兩種可能，為了避免錯誤覆蓋，如果檔案存在則不copy
        #TopicAnalysis_LabelList for CombineTestResult
        for file in [
                "TopicAnalysis_LabelList.txt",
                #"TopicAnalysis_LabelList_Including_NonOccuring.txt",
                ]:
            src = os.path.join(srcDir,file)
            des = os.path.join(desDir,file)
            _copy_or_verify_label_list(src, des)
        if onlyLabelFile == True:
            return
        #模型訓練集統計與標註檔案留存，供分析人員參考
        FNMatchList = list(map(getFNFromFullPath,OSWALK(srcDir,
            FNrePat="(TopicTree.*)|(InfoScoreTable.*)")))
        for file in [
                "dataset.txt",
                "TopicAnalysis_LabelList_Including_NonOccuring.txt",
                ]+FNMatchList:
            src = os.path.join(srcDir,"OnlyForRecord",file)
            des = os.path.join(desDir,"OnlyForRecord",file)
            if os.path.isfile(des):
                continue
            MKDIRandCopy(src, des)


        FNMatchList = list(map(getFNFromFullPath,OSWALK(srcDir,
            FNrePat="dataset_total_.*")))
        for file in [
                ]+FNMatchList:
            src = os.path.join(srcDir,datasetDBDir,file)
            des = os.path.join(desDir,datasetDBDir,file)
            if os.path.isfile(des):
                continue
            MKDIRandCopy(src, des)

def _prepare_classifier(active_plan, *, render_pytorch_command,
                        render_tf_command):
        args = active_plan.args
        BertDatasetSubDir = active_plan.dataset_dir
        outputDir = active_plan.output_dir
        NewBertDatasetSubDir = BertDatasetSubDir
        stage_banner("RunClassfier")
        key_values("RunClassfier workspace", [("WorkDir", NewBertDatasetSubDir)], icon="·")
        MES = f"RunClassfier started. WorkDir is {NewBertDatasetSubDir}."
        BertDatasetSubDir = NewBertDatasetSubDir
        #MPLOGGER = MPlogger(logSubDir=f"{BertDatasetSubDir}/logs")
        MPLOGGER_TCFMain = MPlogger(logSubDir=f"{NewBertDatasetSubDir}/logs",logFile="TCFMain.log")
        MPLOGGER_TCFMain.logW(MES, printOnScreen=False)
        #用來儲存dataset_total_.*檔案位於BertDatasetSubDir下的子目錄。
        datasetDBDir = args.datasetDataBaseSubDir

    #%%檢查AI運算資源
        #如果有GPU的話，確認是否有足夠的free GPU memory，如果沒有的話，
        #進入監看狀態，等有足夠free VRAM，再進行AI推論。
        #freeGPUConformer(ObjectName = args.BertDatasetSubDir).proc()
        #freeGPUConformer(ObjectName = BertDatasetSubDir).proc()
        HybridConformer(ObjectName = BertDatasetSubDir).proc()
    #-------------------------------------------------------------------------
    #%%AI模型訓練或推論
        '''
        if args.BertDatasetSubDir != "":
            BertDatasetSubDir = os.path.join(
                WorkPoolROOT, args.BertDatasetSubDir)
        else:
            #BertDatasetSubDir = os.path.join(
                #BertClassfierPath,f"dataset_{execTime}_{args.ModelType}_pt{args.TRVPort}")
            BertDatasetSubDir = datasetSubDir

        if args.BertDatasetSubDirExt != "":
            BertDatasetSubDir += "_"+args.BertDatasetSubDirExt

        #如果MKDIR，下面又快速直接搬移目錄，跑run_classifier時會報錯（Windows fatal exception: access violation）
        #替代方案為不要MKDIR，直接搬目錄；或者MKDIR，移動每個單檔，但會留下一個空目錄。
        #MKDIR(BertDatasetSubDir)
        MES = "Move {} as {}".format(datasetSubDir, BertDatasetSubDir)
        MPLOGGER_TCFMain.logW(MES)
        #for file in OSWALK(datasetSubDir):
            #des = os.path.join(BertDatasetSubDir,getFNFromFullPath(file))
            #shutil.move(file, des)
        shutil.move(datasetSubDir, BertDatasetSubDir)
        '''

        #print("rdy to query nDict, wait for 100 secs")
        #time.sleep(100)
        stage_start_time = time.time()
        #讀取各測試集資料庫，計算測試本總數，
        #以估算RunClassfier階段預估執行時間，做為TF15推論最大終止時間。
        nDict = {}
        for setsrc, sql3file in [
                ("test","test.sql3"),
                ("fixed_test","dataset_total_with_filename_FixedTest.sql3"),
                ("Elasticsearch","dataset_total_with_filename_ES.sql3")]:
            if setsrc in ["test"]:
                sql3file = os.path.join(BertDatasetSubDir,sql3file)
            elif setsrc in ["fixed_test","Elasticsearch"]:
                sql3file = os.path.join(BertDatasetSubDir,"OnlyForRecord",sql3file)
            query = f'SELECT COUNT() FROM sampleSrc;'
            try:
                if os.path.isfile(sql3file) == True:
                    #time.sleep(1)
                    nDict[setsrc] = sqlite3Query(
                        sql3file, query = query,ListForm = True)[0]
                else:
                    warning(f"Dataset count source missing for {setsrc}; set count to 0. ({sql3file})")
                    nDict[setsrc] = 0
            except Exception as e:
                warning(f"Dataset count query failed for {setsrc}; set count to 0. ({sql3file}: {e})")
                nDict[setsrc] = 0
        nDict["test"] -= nDict["fixed_test"]
        nTotalTest = nDict["test"]+nDict["fixed_test"]+nDict["Elasticsearch"]
        #print("finish query nDict, wait for 100 secs")
        #time.sleep(100)
        #nTotalTest = 16


        #os.chdir(BertClassfierPath)
        if args.train == True:
            OccuringLabelList = WriteOccurringLabelList(BertDatasetSubDir)
            if len(OccuringLabelList) <= 1:
                MES = f"{'-'*50}\n These is only one occuring label {OccuringLabelList} for the training set! This will result RuntimeError: Found dtype Long but expected Float! ABORT! Check your training set."
                MPLOGGER_TCFMain.logW(MES)
                raise Exception


            outputDir = f"{BertClassfierPath}/output_{args.ExecutionTime}_{args.ModelType}"
            MKDIR(outputDir)
            #BatCMD += ("--init_checkpoint=./chinese_rbtl3_L-3_H-1024_A-16/bert_model.ckpt"+LineBreaker)

            #將模型相關標籤檔由BertDatasetSubDir複製到outputDir
            CopyModelRelatedFiles(
                #BertDatasetSubDir=BertDatasetSubDir,outputDir=outputDir)
                srcDir=BertDatasetSubDir,desDir=outputDir)


        testResFile = get_testResFile_Name(
            args.ModelType,BertDatasetSubDir=BertDatasetSubDir,outputDir=outputDir)
        key_values("Prediction output files", [("testResFile", summarize_sequence(testResFile, limit=3))], icon="·")
        #如果訓練模式關閉，且測試模式開啓，使用輸入目錄或進行智慧式選定模型目錄。
        if args.test == True:
            if args.modelDir != "":
                outputDir = args.modelDir
                MES = f"Since args.modelDir is {args.modelDir}, the model dir is reset as this value."
                MPLOGGER_TCFMain.logW(MES,logFile="TCFMain.log")
            else:
                outputDir = freeModelDirConformer(
                    args = args,
                    outputDirsROOT = BertClassfierPath,
                    datasetDirsROOT = args.WorkPoolROOT,
                    #modelType = args.ModelType,
                    testResFile=testResFile).proc()



            #print("outputDir",outputDir)
            #print("BertDatasetSubDir",BertDatasetSubDir)
            #將選中的output模型目錄更名，新增後綴標記 "_Using"，以免被其他程序誤用。
            # Reject stale indices before claiming/renaming a TF model directory.
            # CopyModelRelatedFiles rechecks after acquisition.
            _check_existing_label_list(
                os.path.join(outputDir, _LABEL_LIST_NAME),
                os.path.join(BertDatasetSubDir, _LABEL_LIST_NAME))
            original_outputDir = outputDir
            if args.ModelType in ["TF15Bert"]:
                using_outputDir = outputDir + f"_Using_{args.ExecutionTime}"
                #shutil.move(outputDir,using_outputDir)
                os.rename(outputDir,using_outputDir)
                outputDir = using_outputDir

            testResFile = get_testResFile_Name(
                args.ModelType,BertDatasetSubDir=BertDatasetSubDir,outputDir=outputDir)
            key_values("Prediction output files after retry", [("testResFile", summarize_sequence(testResFile, limit=3))], icon="·")
            #將模型相關標籤檔由outputDir複製到BertDatasetSubDir，續供CombineTestResult使用。
            #print("rdy to CopyModelRelatedFiles from outputDir to BertDatasetSubDir, wait for 100 secs")
            #time.sleep(100)
            CopyModelRelatedFiles(
                srcDir=outputDir,desDir=BertDatasetSubDir,onlyLabelFile=True)
            #print("finished CopyModelRelatedFiles from outputDir to BertDatasetSubDir, wait for 100 secs")
            #time.sleep(100)


        #使用TF1.5 Bert模型(roberta)
        if args.ModelType == "TF15Bert":
            WindowsAnacondaPath = 'd:/ProgramData/Anaconda3'
            WindowsAnacondaPromptCMD = os.path.join(
                WindowsAnacondaPath,'Scripts/activate.bat')

            BatFile = os.path.join(
                BertClassfierPath, "run_classifier_script_automatic_dynamic.bat")
            BatFileTemplateFile = os.path.join(
                BertClassfierPath, "run_classifier_script_automatic_dynamic_template.txt")
            #BatCMD = open(BatFile,'rt',encoding='utf-8').read()
            with open(BatFileTemplateFile, 'rt', encoding='utf-8') as template_file:
                template = template_file.read()
            if args.train != True:
                MES = f"Using the {args.ModelType} model in {outputDir} to predict."
                MPLOGGER_TCFMain.logW(MES,logFile="TCFMain.log")
            BatCMD = render_tf_command(
                args, BertDatasetSubDir, outputDir, template,
                windows="windows" in platform.system().lower())
            run_log = os.path.join(BertDatasetSubDir, "logs", "RunClassfier.log")
            with open(BatFile, 'wt', encoding='utf-8') as batch_file:
                batch_file.write(BatCMD)
            MES = f"RunClassfier command is written to {run_log}"
            MPLOGGER_TCFMain.logW(MES, logFile="TCFMain.log", printOnScreen=False)
            _display_model_command(BatCMD, run_log, background=args.train == True)
            ClearOldTestResFile(BertDatasetSubDir=BertDatasetSubDir,outputDir=outputDir,testResFile=testResFile)


            execution_plan = active_plan.__class__(
                args, BertDatasetSubDir, outputDir, BatCMD, "tf",
                BatFile, WindowsAnacondaPromptCMD if "windows" in platform.system().lower() else None)
            #假設每秒至少推論60個樣本，且至少設為20秒給推論。
            #runclassifier.py的write example速度則假設每秒至少600個
            WatchedTimeBound = max(nTotalTest//60,20)+(nTotalTest)//500


        elif args.ModelType in PYTORCH_MODEL_TYPES:
            BatCMD = render_pytorch_command(
                args, BertDatasetSubDir, outputDir, BertClassfierPath)
            run_log = os.path.join(BertDatasetSubDir, "logs", "RunClassfier.log")
            MES = f"RunClassfier command is written to {run_log}"
            MPLOGGER_TCFMain.logW(MES, logFile="TCFMain.log", printOnScreen=False)
            _display_model_command(BatCMD, run_log, background=args.train == True)
            ClearOldTestResFile(BertDatasetSubDir=BertDatasetSubDir,outputDir=outputDir,testResFile=testResFile)
            execution_plan = active_plan.__class__(
                args, BertDatasetSubDir, outputDir, BatCMD, "pytorch")
            #raise Exception
            #if TestAfterConvert == True:
                #os.system(f"python TextClassification_XLM_Pred.py -mdlDir {outputDir}")
            WatchedTimeBound = 6000

        key_values("Prediction result files", [("testResFile", summarize_sequence(testResFile, limit=3))])
        runtime = {
            "args": args,
            "dataset_dir": BertDatasetSubDir,
            "output_dir": outputDir,
            "test_result_files": testResFile,
            "watched_time_bound": WatchedTimeBound,
            "original_output_dir": locals().get("original_outputDir"),
            "using_output_dir": locals().get("using_outputDir"),
        }
        return {
            "plan": execution_plan,
            "result_files": testResFile,
            "wait_until_stable": lambda filename: WaitUntilFileIsStable(
                filename, WatchedTimeBound=WatchedTimeBound),
            "finalize": lambda _active: _finalize_classifier(runtime),
        }


def _finalize_classifier(runtime):
        args = runtime["args"]
        BertDatasetSubDir = runtime["dataset_dir"]
        testResFile = runtime["test_result_files"]
        outputDir = runtime["output_dir"]

        #WatchedTimeBound = 6000
        #如果是TF15Bert，將預測完的輸出結果移至資料集目錄。
        if args.test == True:
            if args.ModelType in ["TF15Bert"]:
                for filename in testResFile:
                    #src = filename
                    des = os.path.join(
                        BertDatasetSubDir, getFNFromFullPath(filename))
                    shutil.move(filename,des)


            #還原使用的output模型目錄名稱，以釋放此目錄使用權。
            if args.ModelType in ["TF15Bert"]:
                #shutil.move(using_outputDir,original_outputDir)
                os.rename(runtime["using_output_dir"], runtime["original_output_dir"])


def _retry_classifier_handoff(source, destination, *, rename=os.rename,
                              isdir=os.path.isdir, sleep=time.sleep):
    nTryRename = 0
    while nTryRename < 5 and not isdir(destination):
        rename(source, destination)
        nTryRename += 1
        sleep(2)


def _classifier_transition_noreplace(source, destination):
    """Acquire or publish a classifier workspace without replacing a peer."""
    source_path, destination_path = Path(source), Path(destination)
    transitions = (
        ("_rdy_for_RunClassfier", "_is_running_RunClassfier"),
        ("_is_running_RunClassfier", "_rdy_for_CombineTestResult"),
    )
    if not any(
            source_path.name.endswith(old)
            and destination_path == source_path.with_name(
                source_path.name[:-len(old)] + new)
            for old, new in transitions):
        raise ValueError("CLASSIFIER_INVALID_WORKSPACE_TRANSITION")
    if not source_path.is_dir() or _is_link_or_reparse(source_path):
        raise FileNotFoundError("CLASSIFIER_SOURCE_NOT_A_DIRECTORY")
    if os.path.lexists(destination):
        raise FileExistsError("CLASSIFIER_DESTINATION_ALREADY_EXISTS")
    _handoff_rename_noreplace(source, destination)
    # Incomplete cross-volume copy/removal must never count as a successful
    # acquisition or handoff. Leave both copies for explicit inspection.
    if (os.path.lexists(source)
            or not destination_path.is_dir()
            or _is_link_or_reparse(destination_path)):
        raise RuntimeError("CLASSIFIER_WORKSPACE_TRANSITION_INCOMPLETE")


def _classifier_handoff(source, destination):
    # The legacy retry helper remains for explicit compatibility callers,
    # but production must fail closed rather than retry over an existing dir.
    _classifier_transition_noreplace(source, destination)
    stage_done("RunClassfier")
    message = f"RunClassfier is finished. Rename {source} as {destination}"
    key_values("RunClassfier handoff", [("from", source), ("to", destination)])
    MPlogger(logSubDir=f"{destination}/logs", logFile="TCFMain.log").logW(
        message, printOnScreen=False)


def _build_classifier_plan(argv, stage_api):
    setproctitle.setproctitle('CZJRunClassfier')
    if os.getcwd().split(os.path.sep)[-1] in ["DatasetConverter", "BertScript"]:
        os.chdir("../")
        info(f"Change working directory to {os.getcwd()}", icon="📁")
    args = ClassfierOptionParser(argv)
    dataset_dir, output_dir = datasetDirOutputDirPickers(
        args=args, rdy_for_stage="RunClassfier").proc()
    if dataset_dir is None:
        message = f"In {args.WorkPoolROOT}, There is no BertDatasetSubDir ready for RunClassfier! ABORT!"
        MPlogger().logW(message)
        raise Exception
    plan = stage_api.ClassifierPlan(args, dataset_dir, output_dir, "", "pending")
    return plan, {
        "prepare": partial(
            _prepare_classifier,
            render_pytorch_command=stage_api.render_pytorch_command,
            render_tf_command=stage_api.render_tf_command),
        "system": os.system,
        "wait_until_stable": WaitUntilFileIsStable,
        "rename": _classifier_transition_noreplace,
        "warn": warning,
        "handoff": _classifier_handoff,
    }


def main(argv=None, stage_api=None):
    if stage_api is None:
        from BertScript import classifier_stage as stage_api
    plan, adapters = _build_classifier_plan(argv, stage_api)
    result = stage_api.run_classifier_stage(plan, **adapters)
    if plan.args.train is True:
        MPlogger(logSubDir=f"{result}/logs", logFile="TCFMain.log").logW(
            "Start to train model in the background.", printOnScreen=False)
    return result


if __name__ == "__main__":
    main()
