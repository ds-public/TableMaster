using System ;
using System.IO ;

using UnityEditor ;
using UnityEngine ;

namespace TableMasterUnity
{
	/// <summary>
	/// Unity での照合。Assets/TableMasterData の直下の各フォルダに、出力した 4 つのファイルを置いて実行する。
	/// </summary>
	public static class TableCheckMenu
	{
		/// <summary>コマンドでは -batchmode -executeMethod TableMasterUnity.TableCheckMenu.Run で呼ぶ。失敗すると、終了コードは 1 になる。</summary>
		[MenuItem( "Tools/TableMaster/Check" )]
		public static void Run()
		{
			bool good = true ;
			try
			{
				string[] folders = Directory.GetDirectories( Path.Combine( Application.dataPath, "TableMasterData" ) ) ;
				if( folders.Length == 0 )
				{
					throw new InvalidOperationException( "確かめるフォルダがありません。" ) ;
				}
				foreach( string folder in folders )
				{
					Debug.Log( $"TableMaster OK {Path.GetFileName( folder )} {TableCheck.Run( folder )}" ) ;
				}
			}
			catch( Exception exception )
			{
				good = false ;
				Debug.LogException( exception ) ;
			}
			if( Application.isBatchMode )
			{
				EditorApplication.Exit( good ? 0 : 1 ) ;
			}
		}
	}
}
